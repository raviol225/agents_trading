"""
PositionMonitor — tâche de fond qui surveille les positions ouvertes.

Toutes les N secondes (configurable), récupère le prix actuel de chaque position
ouverte et vérifie si le SL ou un TP a été touché. Si oui, ferme la position
et envoie une notification Telegram.
"""
from __future__ import annotations

import asyncio
import logging

from config import Settings
from models.order import OrderSide
from services.base_broker import BaseBroker
from services.telegram_service import TelegramService
from storage.position_store import PositionStore

logger = logging.getLogger(__name__)


async def start_position_monitor(
    settings: Settings,
    broker: BaseBroker,
    store: PositionStore,
    telegram: TelegramService,
) -> None:
    """
    Boucle infinie à lancer comme tâche asyncio au démarrage.
    S'arrête proprement sur CancelledError.
    """
    if not settings.auto_trade_enabled:
        logger.info("[PositionMonitor] Auto-trade disabled — monitor not started")
        return

    interval = settings.position_monitor_interval
    logger.info("[PositionMonitor] Started — checking positions every %ds", interval)

    try:
        while True:
            await asyncio.sleep(interval)
            await _check_all_positions(broker, store, telegram)
    except asyncio.CancelledError:
        logger.info("[PositionMonitor] Shutting down")


async def _check_all_positions(
    broker: BaseBroker,
    store: PositionStore,
    telegram: TelegramService,
) -> None:
    open_positions = await store.get_open()
    if not open_positions:
        return

    logger.debug("[PositionMonitor] Checking %d open position(s)", len(open_positions))

    for position in open_positions:
        try:
            price = await broker.get_current_price(position.symbol, position.exchange)
        except Exception as exc:
            logger.warning(
                "[PositionMonitor] Could not fetch price for %s: %s", position.symbol, exc
            )
            continue

        reason = _check_levels(position, price)
        if reason:
            closed = await broker.close_position(position, price, reason)
            await telegram.send_position_closed(closed)
            logger.info(
                "[PositionMonitor] %s closed at %s reason=%s pnl=%.2f%%",
                position.symbol, price, reason, closed.pnl_pct or 0,
            )


def _check_levels(position, price: float) -> str | None:
    """
    Retourne "TP2", "TP1" ou "SL" si un niveau est atteint, sinon None.
    TP2 est prioritaire sur TP1 (évite de fermer trop tôt si le prix saute).
    """
    if position.side == OrderSide.BUY:
        if price >= position.take_profit_2:
            return "TP2"
        if price >= position.take_profit_1:
            return "TP1"
        if price <= position.stop_loss:
            return "SL"
    else:  # SELL
        if price <= position.take_profit_2:
            return "TP2"
        if price <= position.take_profit_1:
            return "TP1"
        if price >= position.stop_loss:
            return "SL"
    return None
