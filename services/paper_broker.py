"""
PaperBroker — simule un broker de paper trading en local.

Les positions sont stockées en mémoire + fichier JSON.
Les prix sont récupérés en temps réel via Binance (crypto) ou Yahoo Finance (autres).
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

import httpx

from models.analysis import AgentVote
from models.order import OrderSide, Position, PositionStatus
from models.signal import TradingSignal
from services.base_broker import BaseBroker
from storage.position_store import PositionStore

logger = logging.getLogger(__name__)

_CRYPTO_QUOTES = {"USDT", "BTC", "ETH", "BNB", "BUSD", "USDC"}


def _is_crypto(symbol: str) -> bool:
    return any(symbol.upper().endswith(q) for q in _CRYPTO_QUOTES)


class PaperBroker(BaseBroker):
    name = "paper"

    def __init__(self, store: PositionStore) -> None:
        self._store = store
        logger.info("[PaperBroker] Ready — simulated paper trading")

    async def place_order(self, signal: TradingSignal) -> Position:
        position = Position(
            position_id=str(uuid.uuid4()),
            signal_id=signal.signal_id,
            symbol=signal.symbol,
            exchange=signal.exchange,
            side=OrderSide.BUY if signal.action == AgentVote.BUY else OrderSide.SELL,
            entry_price=signal.entry_price,
            stop_loss=signal.stop_loss,
            take_profit_1=signal.take_profit_1,
            take_profit_2=signal.take_profit_2,
            position_size_pct=signal.position_size_pct,
            risk_reward_ratio=signal.risk_reward_ratio,
            opened_at=datetime.now(timezone.utc),
            broker="paper",
        )
        await self._store.save(position)
        logger.info(
            "[PaperBroker] Position opened: %s %s @ %s (id=%s)",
            position.side.value, position.symbol, position.entry_price, position.position_id[:8],
        )
        return position

    async def close_position(self, position: Position, close_price: float, reason: str) -> Position:
        if position.side == OrderSide.BUY:
            pnl_pct = (close_price - position.entry_price) / position.entry_price * 100
        else:
            pnl_pct = (position.entry_price - close_price) / position.entry_price * 100

        status_map = {
            "TP1": PositionStatus.CLOSED_TP1,
            "TP2": PositionStatus.CLOSED_TP2,
            "SL": PositionStatus.CLOSED_SL,
        }
        updated = position.model_copy(update={
            "status": status_map.get(reason, PositionStatus.CLOSED_SL),
            "close_price": close_price,
            "closed_at": datetime.now(timezone.utc),
            "pnl_pct": round(pnl_pct, 3),
        })
        await self._store.update(updated)
        logger.info(
            "[PaperBroker] Position closed (%s): %s %s pnl=%.2f%% (id=%s)",
            reason, position.side.value, position.symbol, pnl_pct, position.position_id[:8],
        )
        return updated

    async def get_current_price(self, symbol: str, exchange: str) -> float:
        if _is_crypto(symbol):
            return await self._binance_price(symbol)
        return await self._yahoo_price(symbol)

    # ── Price fetchers ────────────────────────────────────────────────────────

    @staticmethod
    async def _binance_price(symbol: str) -> float:
        url = f"https://api.binance.com/api/v3/ticker/price?symbol={symbol.upper()}"
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return float(resp.json()["price"])

    @staticmethod
    async def _yahoo_price(symbol: str) -> float:
        yf_symbol = symbol.replace("_", "-")
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yf_symbol}?interval=1m&range=1m"
        headers = {"User-Agent": "Mozilla/5.0"}
        async with httpx.AsyncClient(timeout=10, headers=headers) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            meta = resp.json()["chart"]["result"][0]["meta"]
            return float(meta["regularMarketPrice"])
