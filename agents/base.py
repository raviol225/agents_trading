import asyncio
import json
import logging
import os
import re
import subprocess
import time
from abc import ABC, abstractmethod

from config import Settings
from models.webhook import TradingViewWebhookPayload
from models.analysis import AgentResult, AgentVote

logger = logging.getLogger(__name__)

JSON_CONTRACT = (
    "CRITICAL: Respond with ONLY a raw JSON object — no markdown, no code blocks, no explanation.\n"
    "Required schema:\n"
    '{"vote":"BUY"|"SELL"|"NO_TRADE","confidence":<float 0.0-1.0>,'
    '"reasoning":"<one paragraph>","key_factors":["..."],"warnings":["..."]}'
)


class BaseAgent(ABC):

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._env = {**os.environ, "CLAUDE_CODE_GIT_BASH_PATH": settings.git_bash_path}

    @property
    @abstractmethod
    def agent_name(self) -> str: ...

    @property
    @abstractmethod
    def system_prompt(self) -> str: ...

    @abstractmethod
    def build_user_prompt(self, payload: TradingViewWebhookPayload) -> str: ...

    # Extra CLI args (e.g. --allowedTools for vision agent)
    def extra_cli_args(self) -> list[str]:
        return []

    async def analyze(self, payload: TradingViewWebhookPayload) -> AgentResult:
        start = time.monotonic()
        try:
            user_prompt = self.build_user_prompt(payload)
            raw = await self._call_cli(user_prompt)
            elapsed = (time.monotonic() - start) * 1000
            return self._parse(raw, elapsed)
        except Exception as exc:
            elapsed = (time.monotonic() - start) * 1000
            logger.error("[%s] error: %s", self.agent_name, exc)
            return AgentResult(
                agent_name=self.agent_name,
                vote=AgentVote.NO_TRADE,
                confidence=0.0,
                reasoning=f"Agent error: {exc}",
                warnings=[str(exc)],
                processing_time_ms=elapsed,
            )

    async def _call_cli(self, user_prompt: str) -> str:
        full_system = self.system_prompt + "\n\n" + JSON_CONTRACT
        cmd = [
            self._settings.claude_cmd,
            "-p", user_prompt,
            "--system-prompt", full_system,
            "--output-format", "json",
            "--no-session-persistence",
            "--max-turns", "1",
        ] + self.extra_cli_args()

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
            # Strip markdown code fences if Claude wraps anyway
            text = re.sub(r"```(?:json)?\s*", "", raw).strip().rstrip("`").strip()
            data = json.loads(text)
            return AgentResult(
                agent_name=self.agent_name,
                vote=AgentVote(data["vote"]),
                confidence=float(data.get("confidence", 0.5)),
                reasoning=data.get("reasoning", ""),
                key_factors=data.get("key_factors", []),
                warnings=data.get("warnings", []),
                processing_time_ms=elapsed_ms,
            )
        except Exception as exc:
            logger.warning("[%s] parse error: %s | raw: %.200s", self.agent_name, exc, raw)
            return AgentResult(
                agent_name=self.agent_name,
                vote=AgentVote.NO_TRADE,
                confidence=0.0,
                reasoning=f"Parse failed: {exc}. Raw: {raw[:300]}",
                warnings=["JSON parse failed"],
                processing_time_ms=elapsed_ms,
            )
