from pydantic import BaseModel, ConfigDict, field_validator
from typing import Optional, Literal
from datetime import datetime


class OHLCData(BaseModel):
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    timestamp: Optional[int] = None  # Unix ms from TradingView


class IndicatorData(BaseModel):
    rsi: Optional[float] = None
    macd: Optional[float] = None
    macd_signal: Optional[float] = None
    macd_histogram: Optional[float] = None
    bb_upper: Optional[float] = None
    bb_middle: Optional[float] = None
    bb_lower: Optional[float] = None
    bb_width: Optional[float] = None
    atr: Optional[float] = None
    ema_20: Optional[float] = None
    ema_50: Optional[float] = None
    ema_200: Optional[float] = None
    adx: Optional[float] = None
    stoch_k: Optional[float] = None
    stoch_d: Optional[float] = None
    volume_sma: Optional[float] = None


class TradingViewWebhookPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # Identity
    symbol: str
    exchange: str = "UNKNOWN"
    timeframe: str = "1H"
    strategy_name: Optional[str] = None

    # Candle data
    current: OHLCData
    previous: Optional[OHLCData] = None

    # Indicators
    indicators: IndicatorData = IndicatorData()

    # Optional chart screenshot (base64 PNG/JPEG)
    chart_image_base64: Optional[str] = None
    chart_image_media_type: Literal["image/png", "image/jpeg"] = "image/png"

    # Context
    alert_message: Optional[str] = None
    account_balance: Optional[float] = None

    # Analysis mode: "live" = normal bar-close trade signal
    #                "pre_session" = market closed / pre-open outlook analysis
    analysis_mode: Literal["live", "pre_session"] = "live"

    @field_validator("symbol")
    @classmethod
    def uppercase_symbol(cls, v: str) -> str:
        return v.upper().strip()
