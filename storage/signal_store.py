import asyncio
import json
import logging
from collections import deque
from pathlib import Path
from typing import Optional

from models.signal import TradingSignal

logger = logging.getLogger(__name__)


class SignalStore:

    def __init__(self, max_size: int = 100, persist_path: Optional[str] = None) -> None:
        self._signals: deque[TradingSignal] = deque(maxlen=max_size)
        self._lock = asyncio.Lock()
        self._persist_path = Path(persist_path) if persist_path else None
        self._load_from_disk()

    _MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB — refuse to load bloated/corrupt files

    def _load_from_disk(self) -> None:
        if not self._persist_path or not self._persist_path.exists():
            return
        if self._persist_path.stat().st_size > self._MAX_FILE_SIZE:
            logger.error("signals.json exceeds 50 MB — skipping load to prevent memory exhaustion")
            return
        try:
            data = json.loads(self._persist_path.read_text(encoding="utf-8"))
            for item in data:
                self._signals.append(TradingSignal.model_validate(item))
            logger.info("Loaded %d signals from disk", len(self._signals))
        except Exception as exc:
            logger.warning("Could not load signals from disk: %s", exc)

    async def save(self, signal: TradingSignal) -> None:
        async with self._lock:
            self._signals.append(signal)
            if self._persist_path:
                try:
                    data = [s.model_dump(mode="json") for s in self._signals]
                    self._persist_path.write_text(
                        json.dumps(data, indent=2, default=str),
                        encoding="utf-8",
                    )
                except Exception as exc:
                    logger.warning("Could not persist signal: %s", exc)

    def get_all(
        self,
        limit: int = 20,
        symbol: Optional[str] = None,
    ) -> list[TradingSignal]:
        results = list(reversed(list(self._signals)))
        if symbol:
            results = [s for s in results if s.symbol == symbol.upper()]
        return results[:limit]

    def get_by_id(self, signal_id: str) -> Optional[TradingSignal]:
        for s in self._signals:
            if s.signal_id == signal_id:
                return s
        return None

    def count(self) -> int:
        return len(self._signals)
