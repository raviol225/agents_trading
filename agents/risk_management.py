from config import Settings
from models.webhook import TradingViewWebhookPayload
from models.analysis import AgentVote
from dataclasses import dataclass
from typing import Optional


@dataclass
class RiskResult:
    action: AgentVote
    entry_price: Optional[float]
    stop_loss: Optional[float]
    take_profit_1: Optional[float]
    take_profit_2: Optional[float]
    position_size_pct: Optional[float]
    risk_reward_ratio: Optional[float]
    execution_notes: str
    risk_warnings: list[str]


class RiskManagementAgent:
    """Pure math agent — no Claude API call. Computes SL/TP/size."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def compute(
        self,
        payload: TradingViewWebhookPayload,
        direction: AgentVote,
    ) -> RiskResult:
        warnings: list[str] = []

        if direction == AgentVote.NO_TRADE:
            return RiskResult(
                action=AgentVote.NO_TRADE,
                entry_price=None,
                stop_loss=None,
                take_profit_1=None,
                take_profit_2=None,
                position_size_pct=None,
                risk_reward_ratio=None,
                execution_notes="No trade signal — risk management not applicable.",
                risk_warnings=[],
            )

        price = payload.current.close
        atr = payload.indicators.atr
        balance = payload.account_balance or self._settings.default_account_balance

        # ATR-based stop distance
        if atr and atr > 0:
            stop_distance = atr * self._settings.atr_stop_multiplier
        else:
            # Fallback: 0.5% of price
            stop_distance = price * 0.005
            warnings.append("ATR not available — using 0.5% price fallback for stop distance")

        is_buy = direction == AgentVote.BUY

        entry = price
        stop_loss = entry - stop_distance if is_buy else entry + stop_distance
        tp1 = entry + (stop_distance * self._settings.default_risk_reward) if is_buy \
              else entry - (stop_distance * self._settings.default_risk_reward)
        tp2 = entry + (stop_distance * self._settings.default_risk_reward * 1.5) if is_buy \
              else entry - (stop_distance * self._settings.default_risk_reward * 1.5)

        # Actual R:R check
        profit_distance = abs(tp1 - entry)
        rr = profit_distance / stop_distance if stop_distance > 0 else 0

        if rr < self._settings.min_risk_reward:
            warnings.append(f"R:R {rr:.2f} below minimum {self._settings.min_risk_reward} — forced NO_TRADE")
            return RiskResult(
                action=AgentVote.NO_TRADE,
                entry_price=None,
                stop_loss=None,
                take_profit_1=None,
                take_profit_2=None,
                position_size_pct=None,
                risk_reward_ratio=rr,
                execution_notes="Risk/reward ratio insufficient.",
                risk_warnings=warnings,
            )

        # Position sizing: risk 1% of balance
        risk_amount = balance * (self._settings.max_risk_pct / 100)
        # Position size in $ notional: risk_amount / stop_distance_as_pct_of_price
        stop_pct = stop_distance / entry
        position_size_pct = (self._settings.max_risk_pct / 100) / stop_pct * 100

        # Cap at 10x leverage equivalent
        position_size_pct = min(position_size_pct, 10.0)

        notes = (
            f"{'BUY' if is_buy else 'SELL'} at market. "
            f"Stop {self._settings.atr_stop_multiplier}×ATR "
            f"({'below' if is_buy else 'above'} entry). "
            f"TP1 at {self._settings.default_risk_reward}R, TP2 at {self._settings.default_risk_reward * 1.5}R."
        )

        return RiskResult(
            action=direction,
            entry_price=round(entry, 6),
            stop_loss=round(stop_loss, 6),
            take_profit_1=round(tp1, 6),
            take_profit_2=round(tp2, 6),
            position_size_pct=round(position_size_pct, 2),
            risk_reward_ratio=round(rr, 2),
            execution_notes=notes,
            risk_warnings=warnings,
        )
