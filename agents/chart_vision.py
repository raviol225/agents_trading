import base64
import json
import logging
import os
import subprocess
import tempfile
import time

from config import Settings
from models.webhook import TradingViewWebhookPayload
from models.analysis import AgentResult, AgentVote
from .base import BaseAgent

logger = logging.getLogger(__name__)


class ChartVisionAgent(BaseAgent):

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)

    @property
    def agent_name(self) -> str:
        return "ChartVision"

    @property
    def system_prompt(self) -> str:
        return (
            "You are Agent 2 — Chart Vision. "
            "Analyze the TradingView chart screenshot. Identify: "
            "trend direction, candlestick patterns (engulfing, pin bar, doji, etc.), "
            "support and resistance levels, trend lines, breakout or breakdown structures, "
            "liquidity sweeps, consolidation zones, and any visible indicator signals "
            "(RSI divergence, MACD cross, BB squeeze/expansion). "
            "Only BUY or SELL on clearly visible high-probability setups. "
            "Vote NO_TRADE when no clear pattern is visible."
        )

    def extra_cli_args(self) -> list[str]:
        # Allow Claude to read the temp image file
        return ["--allowedTools", "Read", "--max-turns", "3"]

    def build_user_prompt(self, payload: TradingViewWebhookPayload) -> str:
        # Called only when image is available (see analyze() override)
        return ""

    async def analyze(self, payload: TradingViewWebhookPayload) -> AgentResult:
        if not payload.chart_image_base64:
            return AgentResult(
                agent_name=self.agent_name,
                vote=AgentVote.NO_TRADE,
                confidence=0.0,
                reasoning="No chart image provided. Visual analysis skipped.",
                warnings=["chart_image_base64 is null — vision agent disabled for this signal"],
            )

        start = time.monotonic()
        tmp_path = None
        try:
            # Decode base64 → temp PNG file
            img_bytes = base64.b64decode(payload.chart_image_base64)
            with tempfile.NamedTemporaryFile(
                suffix=".png", delete=False, prefix="chart_"
            ) as f:
                f.write(img_bytes)
                tmp_path = f.name

            prompt = (
                f"Read the chart image at this exact path: {tmp_path}\n\n"
                f"This is a {payload.timeframe} chart for {payload.symbol} on {payload.exchange}. "
                f"Current price: {payload.current.close}. "
                "After reading the image, analyze it and provide your trading vote."
            )

            raw = await self._call_cli(prompt)
            elapsed = (time.monotonic() - start) * 1000
            return self._parse(raw, elapsed)

        except Exception as exc:
            elapsed = (time.monotonic() - start) * 1000
            logger.error("[ChartVision] error: %s", exc)
            return AgentResult(
                agent_name=self.agent_name,
                vote=AgentVote.NO_TRADE,
                confidence=0.0,
                reasoning=f"Vision agent error: {exc}",
                warnings=[str(exc)],
                processing_time_ms=elapsed,
            )
        finally:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)
