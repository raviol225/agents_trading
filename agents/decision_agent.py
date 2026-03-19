"""
DecisionAgent — Claude-powered Chief Decision Officer.

Receives all 5 specialist agent analyses (vote + reasoning + key_factors)
plus the preliminary math aggregation, and produces a final synthesis
with an enriched BUY/SELL/NO_TRADE decision.
"""
import asyncio
import json
import logging
import os
import re
import subprocess
import time

from config import Settings
from models.webhook import TradingViewWebhookPayload
from models.analysis import AgentResult, AgentVote, AggregatedAnalysis

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are the Chief Trading Officer — the final decision maker on a 7-agent institutional AI trading desk. "
    "You receive the analyses of 5 specialist agents (DataAnalysis, ChartVision, MarketStructure, "
    "MomentumVolatility, MacroContext) as well as a preliminary weighted vote from the math aggregator. "
    "\n\nYour job:\n"
    "1. Synthesize each agent's reasoning holistically — do not just count votes.\n"
    "2. Identify convergent themes that reinforce the trade thesis.\n"
    "3. Identify divergent signals or warnings that weaken the thesis.\n"
    "4. Apply institutional trading discipline: only approve clean, high-probability setups.\n"
    "5. For PRE_SESSION mode: provide a directional OUTLOOK for market open — "
    "   you are not entering a trade now, but positioning the team for when the market opens.\n"
    "\nBe concise, decisive, and honest about uncertainty."
)

JSON_CONTRACT = (
    "CRITICAL: Respond with ONLY a raw JSON object — no markdown, no code blocks, no explanation.\n"
    "Required schema:\n"
    '{"vote":"BUY"|"SELL"|"NO_TRADE","confidence":<float 0.0-1.0>,'
    '"reasoning":"<two to three sentences synthesizing all agents>","key_factors":["..."],'
    '"warnings":["..."],"synthesis":"<one paragraph overall market narrative>"}'
)


class DecisionAgent:
    """Claude-powered final decision agent. Not a BaseAgent subclass — different interface."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._env = {**os.environ, "CLAUDE_CODE_GIT_BASH_PATH": settings.git_bash_path}

    async def decide(
        self,
        payload: TradingViewWebhookPayload,
        agent_results: list[AgentResult],
        math_agg: AggregatedAnalysis,
    ) -> AgentResult:
        start = time.monotonic()
        try:
            user_prompt = self._build_prompt(payload, agent_results, math_agg)
            raw = await self._call_cli(user_prompt)
            elapsed = (time.monotonic() - start) * 1000
            return self._parse(raw, elapsed)
        except Exception as exc:
            elapsed = (time.monotonic() - start) * 1000
            logger.error("[DecisionAgent] error: %s", exc)
            # Fallback: trust math aggregation
            return AgentResult(
                agent_name="DecisionAgent",
                vote=math_agg.final_vote,
                confidence=math_agg.weighted_confidence * 0.8,
                reasoning=f"Decision agent failed ({exc}), falling back to math aggregation.",
                warnings=[str(exc)],
                processing_time_ms=elapsed,
            )

    def _build_prompt(
        self,
        payload: TradingViewWebhookPayload,
        results: list[AgentResult],
        math_agg: AggregatedAnalysis,
    ) -> str:
        mode = payload.analysis_mode
        agent_summaries = [
            {
                "agent": r.agent_name,
                "vote": r.vote.value,
                "confidence": round(r.confidence, 2),
                "reasoning": r.reasoning,
                "key_factors": r.key_factors,
                "warnings": r.warnings,
            }
            for r in results
        ]

        data = {
            "symbol": payload.symbol,
            "timeframe": payload.timeframe,
            "current_price": payload.current.close,
            "analysis_mode": mode,
            "math_aggregation": {
                "preliminary_vote": math_agg.final_vote.value,
                "weighted_score": round(math_agg.weighted_confidence, 3),
                "vote_counts": math_agg.vote_summary,
                "math_reasoning": math_agg.aggregation_reasoning,
            },
            "agent_analyses": agent_summaries,
        }

        if mode == "pre_session":
            data["instruction"] = (
                "Market is currently CLOSED or in PRE-SESSION. "
                "Provide a directional outlook for the next session open. "
                "Vote = most likely direction at open. "
                "Be clear this is a pre-session forecast, not an immediate trade entry."
            )

        return json.dumps(data, indent=2)

    async def _call_cli(self, user_prompt: str) -> str:
        full_system = SYSTEM_PROMPT + "\n\n" + JSON_CONTRACT
        cmd = [
            self._settings.claude_cmd,
            "-p", user_prompt,
            "--system-prompt", full_system,
            "--output-format", "json",
            "--no-session-persistence",
            "--max-turns", "1",
        ]

        proc = await asyncio.to_thread(
            subprocess.run,
            cmd,
            capture_output=True,
            text=True,
            timeout=self._settings.claude_timeout,
            env=self._env,
        )

        if proc.returncode != 0:
            raise RuntimeError(f"CLI exited {proc.returncode}: {proc.stderr[:300]}")

        outer = json.loads(proc.stdout)

        if outer.get("is_error"):
            raise RuntimeError(f"Claude reported error: {outer.get('result', '')[:200]}")

        return outer.get("result", "")

    def _parse(self, raw: str, elapsed_ms: float) -> AgentResult:
        try:
            text = re.sub(r"```(?:json)?\s*", "", raw).strip().rstrip("`").strip()
            data = json.loads(text)
            result = AgentResult(
                agent_name="DecisionAgent",
                vote=AgentVote(data["vote"]),
                confidence=float(data.get("confidence", 0.5)),
                reasoning=data.get("reasoning", ""),
                key_factors=data.get("key_factors", []),
                warnings=data.get("warnings", []),
                processing_time_ms=elapsed_ms,
            )
            # Stash the synthesis in key_factors[0] with a sentinel if present
            # (synthesis is returned separately via get_synthesis)
            result._synthesis = data.get("synthesis", "")  # type: ignore[attr-defined]
            return result
        except Exception as exc:
            logger.warning("[DecisionAgent] parse error: %s | raw: %.200s", exc, raw)
            return AgentResult(
                agent_name="DecisionAgent",
                vote=AgentVote.NO_TRADE,
                confidence=0.0,
                reasoning=f"Parse failed: {exc}",
                warnings=["JSON parse failed"],
                processing_time_ms=elapsed_ms,
            )

    @staticmethod
    def extract_synthesis(result: AgentResult) -> str:
        """Retrieve the synthesis text stored on the result object."""
        return getattr(result, "_synthesis", result.reasoning)
