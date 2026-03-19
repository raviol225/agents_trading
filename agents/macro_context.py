import json
from config import Settings
from models.webhook import TradingViewWebhookPayload
from services.market_context import MarketContext
from .base import BaseAgent


class MacroContextAgent(BaseAgent):
    """Agent 5 — receives auto-detected market context, no manual config."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self._ctx: MarketContext | None = None

    def set_context(self, ctx: MarketContext) -> None:
        """Called by orchestrator before analyze() — injects auto-detected context."""
        self._ctx = ctx

    @property
    def agent_name(self) -> str:
        return "MacroContext"

    @property
    def system_prompt(self) -> str:
        return (
            "You are Agent 5 — Macro Context. "
            "Assess the broader trading environment. Consider: "
            "- Session quality: London/NY overlap is prime for forex and indices. "
            "  Asia session is low-quality for non-Asian instruments. "
            "  Crypto trades 24/7 but weekends have lower institutional flow. "
            "- Asset-specific risk: Crypto is more volatile, forex requires session liquidity, "
            "  indices follow US market hours. "
            "- EMA200 distance: price extended >5% above/below EMA200 = mean reversion risk. "
            "- ATR relative to price: high ATR% = unpredictable environment. "
            "- Session quality already pre-assessed (PRIME/NORMAL/AVOID): "
            "  factor this into your vote. AVOID sessions should strongly push NO_TRADE."
        )

    def build_user_prompt(self, payload: TradingViewWebhookPayload) -> str:
        ind = payload.indicators
        c = payload.current

        ema200_dist = None
        if ind.ema_200 and ind.ema_200 > 0:
            ema200_dist = round((c.close - ind.ema_200) / ind.ema_200 * 100, 2)

        atr_pct = round(ind.atr / c.close * 100, 3) if ind.atr else None

        ctx = self._ctx
        data = {
            "symbol": payload.symbol,
            "exchange": payload.exchange,
            "timeframe": payload.timeframe,
            "analysis_mode": payload.analysis_mode,
            "auto_detected": {
                "asset_class":     ctx.asset_class.value if ctx else "unknown",
                "session":         ctx.session.value if ctx else "unknown",
                "session_quality": ctx.session_quality if ctx else "unknown",
                "session_notes":   ctx.session_notes if ctx else "",
                "is_weekend":      ctx.is_weekend if ctx else False,
                "utc_hour":        ctx.utc_hour if ctx else None,
            },
            "price": c.close,
            "ema_200": ind.ema_200,
            "ema_200_distance_pct": ema200_dist,
            "ema_long_term_bias": (
                "EXTENDED ABOVE — mean reversion risk" if ema200_dist and ema200_dist > 5
                else "EXTENDED BELOW — mean reversion risk" if ema200_dist and ema200_dist < -5
                else "near EMA200 — no overextension"
            ) if ema200_dist is not None else "unknown",
            "atr_pct_of_price": atr_pct,
            "alert_message": payload.alert_message,
        }

        if payload.analysis_mode == "pre_session":
            data["pre_session_instruction"] = (
                "Market is currently CLOSED. This is a pre-session outlook request. "
                "Assess macro conditions, last session close context, and probable direction at next open. "
                "Do NOT penalize for session quality — the user knows the market is closed."
            )

        return json.dumps(data, indent=2)
