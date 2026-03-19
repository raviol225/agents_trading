import json
from config import Settings
from models.webhook import TradingViewWebhookPayload
from .base import BaseAgent


class MarketStructureAgent(BaseAgent):

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)

    @property
    def agent_name(self) -> str:
        return "MarketStructure"

    @property
    def system_prompt(self) -> str:
        return (
            "You are Agent 3 — Market Structure. "
            "Determine market structure using price logic and EMA relationships. "
            "Identify: higher highs/higher lows (uptrend), lower highs/lower lows (downtrend), "
            "range-bound markets, breakout structures, and pullback setups. "
            "Assess whether price is at key support or resistance. "
            "EMA alignment is critical: price above all EMAs = bullish structure, below = bearish. "
            "Reject trades when structure is unclear or range-bound."
        )

    def build_user_prompt(self, payload: TradingViewWebhookPayload) -> str:
        c = payload.current
        p = payload.previous
        ind = payload.indicators

        structure = {}

        if ind.ema_20 and ind.ema_50 and ind.ema_200:
            price = c.close
            structure["price_vs_ema20"] = "above" if price > ind.ema_20 else "below"
            structure["price_vs_ema50"] = "above" if price > ind.ema_50 else "below"
            structure["price_vs_ema200"] = "above" if price > ind.ema_200 else "below"
            structure["ema20_vs_ema50"] = "above" if ind.ema_20 > ind.ema_50 else "below"
            structure["ema50_vs_ema200"] = "above" if ind.ema_50 > ind.ema_200 else "below"

        if ind.bb_upper and ind.bb_lower and ind.bb_middle:
            bb_pos = (c.close - ind.bb_lower) / (ind.bb_upper - ind.bb_lower)
            structure["bollinger_position_pct"] = round(bb_pos * 100, 1)
            structure["near_bb_upper"] = c.close > ind.bb_upper * 0.99
            structure["near_bb_lower"] = c.close < ind.bb_lower * 1.01

        if p:
            candle_comparison = {
                "prev_high": p.high,
                "prev_low": p.low,
                "current_high_vs_prev": "higher" if c.high > p.high else "lower",
                "current_low_vs_prev": "higher" if c.low > p.low else "lower",
            }
            structure["candle_comparison"] = candle_comparison

        data = {
            "symbol": payload.symbol,
            "timeframe": payload.timeframe,
            "price": c.close,
            "ema_20": ind.ema_20,
            "ema_50": ind.ema_50,
            "ema_200": ind.ema_200,
            "bb_upper": ind.bb_upper,
            "bb_middle": ind.bb_middle,
            "bb_lower": ind.bb_lower,
            "atr": ind.atr,
            "adx": ind.adx,
            "structure_metrics": structure,
        }

        return json.dumps(data, indent=2)
