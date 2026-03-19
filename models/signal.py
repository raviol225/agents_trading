from pydantic import BaseModel
from typing import Optional
from datetime import datetime
from .analysis import AgentVote, AggregatedAnalysis


class TradingSignal(BaseModel):
    signal_id: str
    symbol: str
    exchange: str
    timeframe: str
    timestamp: datetime

    # Decision
    action: AgentVote
    confidence: float

    # Trade parameters (None if NO_TRADE)
    entry_price: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit_1: Optional[float] = None
    take_profit_2: Optional[float] = None
    position_size_pct: Optional[float] = None
    risk_reward_ratio: Optional[float] = None

    # Analysis
    analysis: AggregatedAnalysis
    execution_notes: str = ""
    risk_warnings: list[str] = []
    analysis_mode: str = "live"  # "live" | "pre_session"
