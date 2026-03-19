import json
from config import Settings
from models.webhook import TradingViewWebhookPayload
from .base import BaseAgent


class DataAnalysisAgent(BaseAgent):

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)

    @property
    def agent_name(self) -> str:
        return "DataAnalysis"

    @property
    def system_prompt(self) -> str:
        return (
            "You are Agent 1 — Data Analysis. "
            "Analyze raw OHLC and indicator data to determine short/medium-term trend, "
            "momentum, and volatility regime. Focus on: candle structure (body vs wick ratios), "
            "price position relative to EMAs, volume vs SMA, ATR volatility level, "
            "and EMA alignment (bullish/bearish stack). "
            "Be concise and decisive. Reject weak setups with NO_TRADE."
        )

    def build_user_prompt(self, payload: TradingViewWebhookPayload) -> str:
        c = payload.current
        p = payload.previous
        ind = payload.indicators

        candle_body = abs(c.close - c.open)
        candle_range = c.high - c.low
        body_pct = (candle_body / candle_range * 100) if candle_range > 0 else 0
        is_bullish = c.close > c.open

        ema_stack = "unknown"
        if ind.ema_20 and ind.ema_50 and ind.ema_200:
            if ind.ema_20 > ind.ema_50 > ind.ema_200:
                ema_stack = "BULLISH (20>50>200)"
            elif ind.ema_20 < ind.ema_50 < ind.ema_200:
                ema_stack = "BEARISH (20<50<200)"
            else:
                ema_stack = "MIXED"

        vol_vs_avg = None
        if c.volume and ind.volume_sma and ind.volume_sma > 0:
            vol_vs_avg = round(c.volume / ind.volume_sma, 2)

        data = {
            "symbol": payload.symbol,
            "timeframe": payload.timeframe,
            "current_candle": {
                "open": c.open, "high": c.high, "low": c.low, "close": c.close,
                "volume": c.volume,
                "direction": "BULLISH" if is_bullish else "BEARISH",
                "body_pct_of_range": round(body_pct, 1),
            },
            "previous_candle": {
                "open": p.open, "high": p.high, "low": p.low, "close": p.close
            } if p else None,
            "ema_alignment": ema_stack,
            "ema_20": ind.ema_20,
            "ema_50": ind.ema_50,
            "ema_200": ind.ema_200,
            "price_vs_ema20": round((c.close - ind.ema_20) / ind.ema_20 * 100, 3) if ind.ema_20 else None,
            "price_vs_ema50": round((c.close - ind.ema_50) / ind.ema_50 * 100, 3) if ind.ema_50 else None,
            "atr": ind.atr,
            "atr_pct_of_price": round(ind.atr / c.close * 100, 3) if ind.atr else None,
            "volume_vs_sma": vol_vs_avg,
            "rsi": ind.rsi,
            "adx": ind.adx,
        }

        return json.dumps(data, indent=2)
