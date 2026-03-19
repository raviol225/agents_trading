from __future__ import annotations

import asyncio
import json
import logging
from collections import deque
from pathlib import Path
from typing import Optional

from models.order import Position, PositionStatus

logger = logging.getLogger(__name__)


class PositionStore:

    def __init__(self, persist_path: Optional[str] = None) -> None:
        self._positions: dict[str, Position] = {}  # position_id → Position
        self._lock = asyncio.Lock()
        self._path = Path(persist_path) if persist_path else None
        if self._path and self._path.exists():
            self._load()

    # ── Public API ────────────────────────────────────────────────────────────

    async def save(self, position: Position) -> None:
        async with self._lock:
            self._positions[position.position_id] = position
            self._persist()

    async def update(self, position: Position) -> None:
        async with self._lock:
            self._positions[position.position_id] = position
            self._persist()

    async def get_open(self) -> list[Position]:
        async with self._lock:
            return [p for p in self._positions.values() if p.status == PositionStatus.OPEN]

    async def get_all(self) -> list[Position]:
        async with self._lock:
            return list(self._positions.values())

    def count_open(self) -> int:
        return sum(1 for p in self._positions.values() if p.status == PositionStatus.OPEN)

    # ── Persistence ───────────────────────────────────────────────────────────

    def _persist(self) -> None:
        if not self._path:
            return
        try:
            data = [p.model_dump(mode="json") for p in self._positions.values()]
            self._path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.error("PositionStore persist failed: %s", exc)

    _MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB

    def _load(self) -> None:
        if self._path.stat().st_size > self._MAX_FILE_SIZE:
            logger.error("positions.json exceeds 50 MB — skipping load to prevent memory exhaustion")
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            for item in data:
                p = Position.model_validate(item)
                self._positions[p.position_id] = p
            logger.info("PositionStore: loaded %d positions from %s", len(self._positions), self._path)
        except Exception as exc:
            logger.warning("PositionStore: could not load %s: %s", self._path, exc)
