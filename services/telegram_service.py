import logging
from typing import Optional
from config import Settings
from models.signal import TradingSignal
from models.order import Position, PositionStatus, OrderSide
from models.analysis import AgentVote
from .signal_formatter import SignalFormatter

logger = logging.getLogger(__name__)


class TelegramService:

    def __init__(self, settings: Settings) -> None:
        self._token = settings.telegram_bot_token
        self._chat_id = settings.telegram_chat_id
        self._enabled = bool(self._token and self._chat_id)

        if not self._enabled:
            logger.warning("Telegram not configured — notifications disabled")

    async def send_signal(self, signal: TradingSignal) -> None:
        if not self._enabled:
            return

        try:
            from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup
            text = SignalFormatter.to_html(signal)

            # Show action buttons only for actionable live signals
            reply_markup = None
            if signal.action != AgentVote.NO_TRADE and signal.analysis_mode == "live":
                reply_markup = InlineKeyboardMarkup([[
                    InlineKeyboardButton("✅ Prendre l'ordre", callback_data=f"confirm:{signal.signal_id}"),
                    InlineKeyboardButton("❌ Ignorer", callback_data=f"cancel:{signal.signal_id}"),
                ]])

            async with Bot(token=self._token) as bot:
                await bot.send_message(
                    chat_id=self._chat_id,
                    text=text,
                    parse_mode="HTML",
                    reply_markup=reply_markup,
                )
            logger.info("Telegram notification sent for signal %s", signal.signal_id[:8])
        except Exception as exc:
            logger.error("Telegram send failed: %s", exc)

    async def send_auto_executed_signal(
        self, signal: TradingSignal, success: bool, position: Optional[Position] = None
    ) -> None:
        """Notification quand un ordre est auto-exécuté (ou a échoué)."""
        if not self._enabled:
            return
        try:
            from telegram import Bot
            body = SignalFormatter.to_html(signal)
            if success and position:
                header = (
                    f"⚡ <b>AUTO-EXÉCUTÉ [{position.broker.upper()}]</b>"
                    f" — {signal.action.value} {signal.symbol}\n"
                    f"<i>Confiance {signal.confidence * 100:.0f}% ≥ seuil"
                    f" — position <code>{position.position_id[:8]}</code></i>\n"
                    f"<code>{'─' * 32}</code>\n"
                )
            elif success:
                header = (
                    f"⚡ <b>AUTO-EXÉCUTÉ</b> — {signal.action.value} {signal.symbol}\n"
                    f"<i>Confiance {signal.confidence * 100:.0f}% ≥ seuil</i>\n"
                    f"<code>{'─' * 32}</code>\n"
                )
            else:
                header = (
                    f"⚠️ <b>AUTO-EXÉCUTION ÉCHOUÉE</b> — {signal.action.value} {signal.symbol}\n"
                    f"<i>Confiance {signal.confidence * 100:.0f}% ≥ seuil mais l'ordre n'a pas pu être placé</i>\n"
                    f"<code>{'─' * 32}</code>\n"
                )
            async with Bot(token=self._token) as bot:
                await bot.send_message(
                    chat_id=self._chat_id,
                    text=header + body,
                    parse_mode="HTML",
                )
            logger.info(
                "Telegram auto-execution notification sent for signal %s (success=%s)",
                signal.signal_id[:8], success,
            )
        except Exception as exc:
            logger.error("Telegram send_auto_executed_signal failed: %s", exc)

    async def send_position_closed(self, position: Position) -> None:
        """Notification quand une position est fermée par le monitor (SL/TP atteint)."""
        if not self._enabled:
            return
        try:
            from telegram import Bot
            pnl = position.pnl_pct or 0.0
            pnl_sign = "+" if pnl >= 0 else ""

            if position.status == PositionStatus.CLOSED_TP2:
                icon, label = "🎯🎯", "TP2 ATTEINT"
            elif position.status == PositionStatus.CLOSED_TP1:
                icon, label = "🎯", "TP1 ATTEINT"
            else:
                icon, label = "🛑", "STOP LOSS TOUCHÉ"

            direction = "▲" if position.side == OrderSide.BUY else "▼"
            text = (
                f"{icon} <b>{label}</b> — {direction} {position.side.value} {position.symbol}\n"
                f"<code>{'─' * 32}</code>\n"
                f"Entrée:    <code>{position.entry_price:,.6g}</code>\n"
                f"Clôture:   <code>{position.close_price:,.6g}</code>\n"
                f"P&L:       <code>{pnl_sign}{pnl:.2f}%</code>\n"
                f"<code>{'─' * 32}</code>\n"
                f"<code>Position: {position.position_id[:8]} [{position.broker}]</code>"
            )
            async with Bot(token=self._token) as bot:
                await bot.send_message(
                    chat_id=self._chat_id,
                    text=text,
                    parse_mode="HTML",
                )
            logger.info(
                "Telegram position_closed sent: %s %s pnl=%.2f%%",
                position.symbol, position.status.value, pnl,
            )
        except Exception as exc:
            logger.error("Telegram send_position_closed failed: %s", exc)

    async def send_raw(self, text: str) -> None:
        if not self._enabled:
            return
        try:
            from telegram import Bot
            async with Bot(token=self._token) as bot:
                await bot.send_message(
                    chat_id=self._chat_id,
                    text=text,
                    parse_mode="HTML",
                )
        except Exception as exc:
            logger.error("Telegram send_raw failed: %s", exc)
