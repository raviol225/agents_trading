import json
from config import Settings
from models.webhook import TradingViewWebhookPayload
from .base import BaseAgent


class MomentumVolatilityAgent(BaseAgent):

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)

    @property
    def agent_name(self) -> str:
        return "MomentumVolatility"

    @property
    def system_prompt(self) -> str:
        return (
            "You are Agent 4 — Momentum & Volatility. "
            "Evaluate market momentum and volatility to determine if conditions are right for a trade. "
            "RSI guidelines: <30 oversold (potential BUY), >70 overbought (potential SELL), "
            "40-60 is neutral. MACD: histogram expanding in direction = momentum confirmation. "
            "ADX >25 = trending market (tradeable), <20 = choppy (avoid). "
            "Stochastic: <20 oversold, >80 overbought. "
            "Bollinger Band width: narrow = low volatility squeeze (breakout incoming), "
            "wide = high volatility (risk of reversal). "
            "Only confirm a trade when momentum aligns with direction AND volatility is suitable."
        )

    def build_user_prompt(self, payload: TradingViewWebhookPayload) -> str:
        ind = payload.indicators

        momentum_signals = []

        if ind.rsi is not None:
            if ind.rsi < 30:
                momentum_signals.append(f"RSI={ind.rsi:.1f} — OVERSOLD (bullish signal)")
            elif ind.rsi > 70:
                momentum_signals.append(f"RSI={ind.rsi:.1f} — OVERBOUGHT (bearish signal)")
            elif ind.rsi < 45:
                momentum_signals.append(f"RSI={ind.rsi:.1f} — bearish lean")
            elif ind.rsi > 55:
                momentum_signals.append(f"RSI={ind.rsi:.1f} — bullish lean")
            else:
                momentum_signals.append(f"RSI={ind.rsi:.1f} — neutral")

        if ind.macd is not None and ind.macd_signal is not None:
            macd_cross = "bullish cross" if ind.macd > ind.macd_signal else "bearish cross"
            hist_direction = "expanding" if ind.macd_histogram and ind.macd_histogram > 0 else "contracting"
            momentum_signals.append(f"MACD: {macd_cross}, histogram {hist_direction} ({ind.macd_histogram:.4f})")

        if ind.adx is not None:
            if ind.adx > 30:
                momentum_signals.append(f"ADX={ind.adx:.1f} — STRONG trend")
            elif ind.adx > 20:
                momentum_signals.append(f"ADX={ind.adx:.1f} — moderate trend")
            else:
                momentum_signals.append(f"ADX={ind.adx:.1f} — WEAK/CHOPPY market")

        if ind.stoch_k is not None and ind.stoch_d is not None:
            cross = "bullish" if ind.stoch_k > ind.stoch_d else "bearish"
            momentum_signals.append(f"Stoch K={ind.stoch_k:.1f} D={ind.stoch_d:.1f} ({cross} cross)")

        if ind.bb_width is not None:
            if ind.bb_width < 0.02:
                momentum_signals.append(f"BB width={ind.bb_width:.4f} — SQUEEZE (breakout imminent)")
            elif ind.bb_width > 0.08:
                momentum_signals.append(f"BB width={ind.bb_width:.4f} — HIGH volatility")
            else:
                momentum_signals.append(f"BB width={ind.bb_width:.4f} — normal volatility")

        data = {
            "symbol": payload.symbol,
            "timeframe": payload.timeframe,
            "current_price": payload.current.close,
            "momentum_signals": momentum_signals,
            "raw_indicators": {
                "rsi": ind.rsi,
                "macd": ind.macd,
                "macd_signal": ind.macd_signal,
                "macd_histogram": ind.macd_histogram,
                "adx": ind.adx,
                "stoch_k": ind.stoch_k,
                "stoch_d": ind.stoch_d,
                "atr": ind.atr,
                "bb_width": ind.bb_width,
            },
        }

        return json.dumps(data, indent=2)
