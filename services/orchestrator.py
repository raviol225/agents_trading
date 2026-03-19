import asyncio
import uuid
import logging
from datetime import datetime, timezone

from config import Settings
from models.webhook import TradingViewWebhookPayload
from models.analysis import AgentResult, AgentVote, AggregatedAnalysis
from models.signal import TradingSignal
from agents import (
    DataAnalysisAgent,
    ChartVisionAgent,
    MarketStructureAgent,
    MomentumVolatilityAgent,
    MacroContextAgent,
    MLAggregatorAgent,
    RiskManagementAgent,
    DecisionAgent,
)
from services.market_context import build_market_context
from services.pre_filter import PreFilterEngine
from services.screenshotter import Screenshotter

logger = logging.getLogger(__name__)


class TradingOrchestrator:

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._data_agent      = DataAnalysisAgent(settings)
        self._vision_agent    = ChartVisionAgent(settings)
        self._structure_agent = MarketStructureAgent(settings)
        self._momentum_agent  = MomentumVolatilityAgent(settings)
        self._macro_agent     = MacroContextAgent(settings)
        self._ml              = MLAggregatorAgent(settings)
        self._risk            = RiskManagementAgent(settings)
        self._decision        = DecisionAgent(settings)
        self._pre_filter      = PreFilterEngine()
        self._screenshotter   = Screenshotter(settings)

    async def run(self, payload: TradingViewWebhookPayload) -> TradingSignal:
        logger.info("▶ Analysis started: %s %s @ %s [mode=%s]",
                    payload.symbol, payload.timeframe, payload.current.close, payload.analysis_mode)

        # ── Step 1: Auto-detect market context (instant, no Claude) ──────────
        ctx = build_market_context(
            payload.symbol,
            payload.exchange,
            payload.current.timestamp,
        )
        logger.info("  Market context: %s | session=%s [%s]",
                    ctx.asset_class.value, ctx.session.value, ctx.session_quality)

        # ── Step 2: Pre-filter (instant, no Claude) ───────────────────────────
        # pre_session mode bypasses session/weekend blocks so agents can give an opening outlook
        bypass_session = (payload.analysis_mode == "pre_session")
        filter_result = self._pre_filter.run(payload, ctx, bypass_session=bypass_session)
        if not filter_result.passed:
            logger.info("  ✗ Pre-filter blocked: %s", filter_result.reason)
            return self._no_trade_signal(payload, filter_result.reason, "PreFilter")

        logger.info("  ✓ Pre-filter passed")

        # ── Step 3: Auto-capture screenshot (parallel with agents if enabled) ─
        # Inject context into macro agent
        self._macro_agent.set_context(ctx)

        # If TradingView didn't send an image, try auto-capture from screen
        if not payload.chart_image_base64 and self._settings.screenshot_enabled:
            logger.info("  📸 Capturing TradingView screenshot...")
            img_b64 = await self._screenshotter.capture()
            if img_b64:
                # Inject screenshot into a copy of the payload
                payload = payload.model_copy(update={"chart_image_base64": img_b64})
                logger.info("  ✓ Screenshot injected into payload")
            else:
                logger.warning("  ⚠ Screenshot capture failed — vision agent disabled")
        elif payload.chart_image_base64:
            logger.info("  ✓ Chart image provided in webhook payload")
        else:
            logger.info("  ℹ Screenshot disabled — vision agent will vote NO_TRADE")

        # ── Step 4: Run all 5 agents IN PARALLEL ─────────────────────────────
        logger.info("  ⚡ Running 5 agents in parallel...")
        raw_results = await asyncio.gather(
            self._data_agent.analyze(payload),
            self._vision_agent.analyze(payload),
            self._structure_agent.analyze(payload),
            self._momentum_agent.analyze(payload),
            self._macro_agent.analyze(payload),
            return_exceptions=True,
        )

        agent_names = [
            "DataAnalysis", "ChartVision", "MarketStructure",
            "MomentumVolatility", "MacroContext",
        ]
        clean_results: list[AgentResult] = []
        for i, r in enumerate(raw_results):
            if isinstance(r, Exception):
                logger.error("  [%s] exception: %s", agent_names[i], r)
                clean_results.append(AgentResult(
                    agent_name=agent_names[i],
                    vote=AgentVote.NO_TRADE,
                    confidence=0.0,
                    reasoning=f"Unhandled exception: {r}",
                    warnings=[str(r)],
                ))
            else:
                clean_results.append(r)
                logger.info("  [%s] → %s (conf=%.0f%%) [%.0fms]",
                            r.agent_name, r.vote.value,
                            r.confidence * 100, r.processing_time_ms)

        # ── Step 5: ML Aggregation (math weighted vote) ──────────────────────
        aggregated = self._ml.aggregate(
            symbol=payload.symbol,
            timeframe=payload.timeframe,
            results=clean_results,
        )
        logger.info("  ML → %s (conf=%.0f%%) | %s",
                    aggregated.final_vote.value,
                    aggregated.weighted_confidence * 100,
                    aggregated.aggregation_reasoning)

        # ── Step 6: Decision Agent (Claude-powered synthesis) ─────────────────
        logger.info("  🧠 DecisionAgent synthesizing all analyses...")
        decision_result = await self._decision.decide(payload, clean_results, aggregated)
        logger.info("  DecisionAgent → %s (conf=%.0f%%) [%.0fms]",
                    decision_result.vote.value,
                    decision_result.confidence * 100,
                    decision_result.processing_time_ms)

        # Override final vote and confidence with the decision agent's judgment
        synthesis_text = DecisionAgent.extract_synthesis(decision_result)
        aggregated = aggregated.model_copy(update={
            "final_vote": decision_result.vote,
            "weighted_confidence": decision_result.confidence,
            "decision_synthesis": synthesis_text,
            # Append decision result to agent list for full audit trail
            "agent_results": clean_results + [decision_result],
        })

        # ── Step 7: Risk Management ───────────────────────────────────────────
        risk = self._risk.compute(payload, aggregated.final_vote)

        signal = TradingSignal(
            signal_id=str(uuid.uuid4()),
            symbol=payload.symbol,
            exchange=payload.exchange,
            timeframe=payload.timeframe,
            timestamp=datetime.now(timezone.utc),
            action=risk.action,
            confidence=aggregated.weighted_confidence,
            entry_price=risk.entry_price,
            stop_loss=risk.stop_loss,
            take_profit_1=risk.take_profit_1,
            take_profit_2=risk.take_profit_2,
            position_size_pct=risk.position_size_pct,
            risk_reward_ratio=risk.risk_reward_ratio,
            analysis=aggregated,
            execution_notes=risk.execution_notes,
            risk_warnings=risk.risk_warnings,
            analysis_mode=payload.analysis_mode,
        )

        if signal.action != AgentVote.NO_TRADE:
            logger.info("  ✅ SIGNAL: %s | Entry=%s SL=%s TP1=%s R:R=%sx",
                        signal.action, signal.entry_price,
                        signal.stop_loss, signal.take_profit_1, signal.risk_reward_ratio)
        else:
            logger.info("  ⚪ NO_TRADE: %s", aggregated.aggregation_reasoning)

        return signal

    def _no_trade_signal(
        self, payload: TradingViewWebhookPayload, reason: str, filter_name: str
    ) -> TradingSignal:
        """Creates a NO_TRADE signal immediately without running any agents."""
        dummy_result = AgentResult(
            agent_name=filter_name,
            vote=AgentVote.NO_TRADE,
            confidence=1.0,
            reasoning=reason,
            key_factors=[reason],
        )
        aggregated = AggregatedAnalysis(
            symbol=payload.symbol,
            timeframe=payload.timeframe,
            timestamp=datetime.now(timezone.utc),
            agent_results=[dummy_result],
            vote_summary={"BUY": 0, "SELL": 0, "NO_TRADE": 1},
            weighted_confidence=1.0,
            consensus_reached=True,
            final_vote=AgentVote.NO_TRADE,
            aggregation_reasoning=reason,
        )
        return TradingSignal(
            signal_id=str(uuid.uuid4()),
            symbol=payload.symbol,
            exchange=payload.exchange,
            timeframe=payload.timeframe,
            timestamp=datetime.now(timezone.utc),
            action=AgentVote.NO_TRADE,
            confidence=1.0,
            analysis=aggregated,
            execution_notes=reason,
            risk_warnings=[],
            analysis_mode=payload.analysis_mode,
        )
