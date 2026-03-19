from pydantic import BaseModel
from typing import Optional
from enum import Enum
from datetime import datetime


class AgentVote(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    NO_TRADE = "NO_TRADE"


class AgentResult(BaseModel):
    agent_name: str
    vote: AgentVote
    confidence: float  # 0.0 - 1.0
    reasoning: str
    key_factors: list[str] = []
    warnings: list[str] = []
    processing_time_ms: float = 0.0


class AggregatedAnalysis(BaseModel):
    symbol: str
    timeframe: str
    timestamp: datetime
    agent_results: list[AgentResult]
    vote_summary: dict[str, int]
    weighted_confidence: float
    consensus_reached: bool
    final_vote: AgentVote
    aggregation_reasoning: str = ""
    # Synthesis written by the Claude-powered DecisionAgent
    decision_synthesis: str = ""
