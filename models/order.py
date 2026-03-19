from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel


class OrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class PositionStatus(str, Enum):
    OPEN = "OPEN"
    CLOSED_TP1 = "CLOSED_TP1"
    CLOSED_TP2 = "CLOSED_TP2"
    CLOSED_SL = "CLOSED_SL"
    CANCELLED = "CANCELLED"


class Position(BaseModel):
    position_id: str
    signal_id: str
    symbol: str
    exchange: str
    side: OrderSide
    entry_price: float
    stop_loss: float
    take_profit_1: float
    take_profit_2: float
    position_size_pct: float
    risk_reward_ratio: float
    opened_at: datetime
    broker: str = "paper"  # "paper" | "binance" | "ccxt" | etc.

    # Filled when closed
    status: PositionStatus = PositionStatus.OPEN
    close_price: Optional[float] = None
    closed_at: Optional[datetime] = None
    pnl_pct: Optional[float] = None  # realized P&L in %
