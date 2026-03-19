"""
Pre-filter engine — cheap automatic checks that run BEFORE calling Claude agents.
If any filter fails → immediate NO_TRADE, zero Claude calls wasted.
All rules are fully automatic based on asset class, session, and indicator values.
"""
from __future__ import annotations
from dataclasses import dataclass
from models.webhook import TradingViewWebhookPayload
from services.market_context import MarketContext, AssetClass, Session


@dataclass
class FilterResult:
    passed: bool
    reason: str          # human-readable (sent to Telegram if filtered)
    filter_name: str


class PreFilterEngine:
    """
    All filters are auto-configured based on asset class and market conditions.
    The user configures nothing — the system adapts to each instrument.
    """

    def run(
        self,
        payload: TradingViewWebhookPayload,
        ctx: MarketContext,
        bypass_session: bool = False,
    ) -> FilterResult:
        filters = [
            self._session_filter,
            self._weekend_filter,
            self._adx_filter,
            self._volatility_filter,
            self._rsi_extreme_filter,
            self._volume_filter,
        ]
        for f in filters:
            # Pre-session mode: skip session/weekend blocks so agents can give an opening outlook
            if bypass_session and f in (self._session_filter, self._weekend_filter):
                continue
            result = f(payload, ctx)
            if not result.passed:
                return result
        return FilterResult(True, "All pre-filters passed", "none")

    # ── Individual filters ────────────────────────────────────────────────────

    def _session_filter(self, payload: TradingViewWebhookPayload, ctx: MarketContext) -> FilterResult:
        name = "SessionFilter"
        if ctx.session_quality == "AVOID":
            return FilterResult(
                False,
                f"[{name}] {ctx.asset_class.value.upper()} during {ctx.session.value} — {ctx.session_notes}",
                name,
            )
        return FilterResult(True, "session ok", name)

    def _weekend_filter(self, payload: TradingViewWebhookPayload, ctx: MarketContext) -> FilterResult:
        name = "WeekendFilter"
        if ctx.is_weekend and ctx.asset_class != AssetClass.CRYPTO:
            return FilterResult(
                False,
                f"[{name}] {ctx.asset_class.value.upper()} market closed on weekend",
                name,
            )
        # Crypto weekends: allow but downgrade warning (handled in MacroContext agent)
        return FilterResult(True, "weekend ok", name)

    def _adx_filter(self, payload: TradingViewWebhookPayload, ctx: MarketContext) -> FilterResult:
        name = "ADXFilter"
        adx = payload.indicators.adx
        if adx is None:
            return FilterResult(True, "ADX not available — skipping", name)

        # Thresholds differ by asset class
        thresholds = {
            AssetClass.CRYPTO:    16,
            AssetClass.FOREX:     18,
            AssetClass.INDEX:     18,
            AssetClass.EQUITY:    16,
            AssetClass.COMMODITY: 16,
            AssetClass.UNKNOWN:   16,
        }
        min_adx = thresholds.get(ctx.asset_class, 16)
        if adx < min_adx:
            return FilterResult(
                False,
                f"[{name}] ADX={adx:.1f} < {min_adx} — choppy/ranging market, no directional edge",
                name,
            )
        return FilterResult(True, f"ADX={adx:.1f} ok", name)

    def _volatility_filter(self, payload: TradingViewWebhookPayload, ctx: MarketContext) -> FilterResult:
        name = "VolatilityFilter"
        bb_width = payload.indicators.bb_width
        atr = payload.indicators.atr
        price = payload.current.close

        # Extreme BB width = volatility too high (news spike / flash crash)
        if bb_width is not None:
            # Thresholds per asset class
            max_bb = {
                AssetClass.CRYPTO:    0.18,
                AssetClass.FOREX:     0.08,
                AssetClass.INDEX:     0.12,
                AssetClass.EQUITY:    0.15,
                AssetClass.COMMODITY: 0.12,
            }.get(ctx.asset_class, 0.15)

            if bb_width > max_bb:
                return FilterResult(
                    False,
                    f"[{name}] BB width={bb_width:.3f} > {max_bb} — extreme volatility, untradeably wide spread",
                    name,
                )

        # ATR% sanity check (prevent trading during flash events)
        if atr and price > 0:
            atr_pct = atr / price * 100
            max_atr_pct = {
                AssetClass.CRYPTO:    8.0,
                AssetClass.FOREX:     1.5,
                AssetClass.INDEX:     4.0,
                AssetClass.EQUITY:    5.0,
                AssetClass.COMMODITY: 4.0,
            }.get(ctx.asset_class, 5.0)

            if atr_pct > max_atr_pct:
                return FilterResult(
                    False,
                    f"[{name}] ATR={atr_pct:.2f}% of price > {max_atr_pct}% — volatility spike detected",
                    name,
                )

        return FilterResult(True, "volatility ok", name)

    def _rsi_extreme_filter(self, payload: TradingViewWebhookPayload, ctx: MarketContext) -> FilterResult:
        """Block trades when RSI is in extreme territory AGAINST a continuation trade.
        (Agents will handle RSI-based reversal trades separately.)"""
        name = "RSIExtremeFilter"
        rsi = payload.indicators.rsi
        if rsi is None:
            return FilterResult(True, "RSI not available", name)

        # RSI 85+ or 15- = extremely extended, don't enter new continuation
        if rsi > 85:
            return FilterResult(
                False,
                f"[{name}] RSI={rsi:.1f} — extreme overbought, high reversal risk",
                name,
            )
        if rsi < 15:
            return FilterResult(
                False,
                f"[{name}] RSI={rsi:.1f} — extreme oversold, high reversal risk",
                name,
            )
        return FilterResult(True, f"RSI={rsi:.1f} ok", name)

    def _volume_filter(self, payload: TradingViewWebhookPayload, ctx: MarketContext) -> FilterResult:
        """Reject signals on abnormally low volume (< 30% of SMA)."""
        name = "VolumeFilter"
        vol = payload.current.volume
        sma = payload.indicators.volume_sma

        if not vol or not sma or sma <= 0:
            return FilterResult(True, "volume data not available", name)

        ratio = vol / sma
        if ratio < 0.30:
            return FilterResult(
                False,
                f"[{name}] Volume={ratio:.0%} of SMA — dead market, no institutional participation",
                name,
            )
        return FilterResult(True, f"volume={ratio:.0%} of SMA ok", name)
