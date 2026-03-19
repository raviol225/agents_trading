"""
AutoExecutor — décide si un signal doit être auto-exécuté et délègue au broker.

Pour passer d'un broker à l'autre, ne modifiez pas ce fichier.
Changez uniquement get_broker() dans api/dependencies.py.
"""
from __future__ import annotations

import logging
from typing import Optional

from config import Settings
from models.analysis import AgentVote
from models.order import Position
from models.signal import TradingSignal
from services.base_broker import BaseBroker

logger = logging.getLogger(__name__)


class AutoExecutor:

    def __init__(self, settings: Settings, broker: BaseBroker) -> None:
        self._min_confidence = settings.auto_trade_min_confidence
        self._enabled = settings.auto_trade_enabled
        self._broker = broker

        if self._enabled:
            logger.info(
                "[AutoExecutor] Enabled via %s broker — threshold: %.0f%%",
                broker.name, self._min_confidence * 100,
            )
        else:
            logger.info("[AutoExecutor] Disabled (AUTO_TRADE_ENABLED=false)")

    def should_auto_execute(self, signal: TradingSignal) -> bool:
        """Retourne True si le signal doit être exécuté automatiquement."""
        if not self._enabled:
            return False
        if signal.action == AgentVote.NO_TRADE:
            return False
        if signal.analysis_mode != "live":
            return False
        if signal.confidence < self._min_confidence:
            return False
        return True

    async def execute(self, signal: TradingSignal) -> tuple[bool, Optional[Position]]:
        """
        Exécute le signal via le broker.
        Retourne (succès, position) ou (False, None) en cas d'erreur.
        """
        try:
            position = await self._broker.place_order(signal)
            return True, position
        except Exception as exc:
            logger.error("[AutoExecutor] Order failed for %s: %s", signal.symbol, exc)
            return False, None
