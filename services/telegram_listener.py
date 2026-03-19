"""
Telegram command listener — listens for /analyse commands and runs on-demand analysis.

Usage in Telegram:
  /analyse BTCUSDT 1H
  /analyse EURUSD 4H pre_session
  /analyse SPY 1D
  /analyse              ← shows help

The bot replies with a status message, runs the analysis, then sends the signal.
"""
from __future__ import annotations

import asyncio
import logging
import re

from telegram import Bot, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

from config import Settings
from services.data_fetcher import fetch_payload
from services.orchestrator import TradingOrchestrator
from services.telegram_service import TelegramService
from storage.signal_store import SignalStore

logger = logging.getLogger(__name__)

HELP_TEXT = (
    "📊 <b>On-Demand Analysis</b>\n\n"
    "<b>Usage:</b>\n"
    "<code>/analyse SYMBOL TIMEFRAME [pre_session]</code>\n\n"
    "<b>Examples:</b>\n"
    "<code>/analyse BTCUSDT 1H</code>\n"
    "<code>/analyse EURUSD 4H</code>\n"
    "<code>/analyse SPY 1D</code>\n"
    "<code>/analyse XAUUSD 4H pre_session</code>\n\n"
    "<b>Timeframes:</b> 1m 5m 15m 30m 1h 2h 4h 1d 1w\n"
    "<b>Sources:</b> Binance (crypto) · Yahoo Finance (forex/stocks/indices)\n\n"
    "Add <code>pre_session</code> to get a directional outlook when market is closed."
)


async def _run_analysis(
    symbol: str,
    timeframe: str,
    mode: str,
    orchestrator: TradingOrchestrator,
    telegram: TelegramService,
    store: SignalStore,
    bot: Bot,
    chat_id: str,
) -> None:
    """Fetch data, run full pipeline, send result. Runs in background."""
    try:
        # 1. Fetch live data
        payload = await fetch_payload(symbol, timeframe, mode)
        logger.info("[TelegramListener] data fetched: %s %s close=%s",
                    symbol, timeframe, payload.current.close)

        # 2. Run analysis pipeline
        signal = await orchestrator.run(payload)

        # 3. Persist
        await store.save(signal)

        # 4. Send signal via existing Telegram service
        await telegram.send_signal(signal)

    except ValueError as e:
        await bot.send_message(chat_id=chat_id, text=f"❌ <b>Error:</b> {e}", parse_mode="HTML")
    except Exception as e:
        logger.error("[TelegramListener] analysis failed for %s %s: %s", symbol, timeframe, e)
        await bot.send_message(
            chat_id=chat_id,
            text=f"❌ <b>Analyse échouée pour {symbol} {timeframe}</b> — vérifier les logs serveur.",
            parse_mode="HTML",
        )


def _make_callback_handler(allowed_chat_id: str):
    async def handle_order(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if query is None:
            return

        chat_id = str(update.effective_chat.id)
        if allowed_chat_id and chat_id != allowed_chat_id:
            logger.warning("[TelegramListener] Unauthorized callback from chat %s", chat_id)
            return

        await query.answer()

        data = query.data or ""
        if not re.match(r"^(confirm|cancel):[a-f0-9\-]{36}$", data):
            return

        action, signal_id = data.split(":", 1)
        short_id = signal_id[:8]

        # Remove buttons from the original message so it can't be clicked again
        await query.edit_message_reply_markup(reply_markup=None)

        if action == "confirm":
            await query.message.reply_text(
                f"✅ <b>Ordre pris</b> — Signal <code>{short_id}</code>",
                parse_mode="HTML",
            )
            logger.info("[TelegramListener] Order CONFIRMED for signal %s", short_id)
        elif action == "cancel":
            await query.message.reply_text(
                f"❌ <b>Ordre ignoré</b> — Signal <code>{short_id}</code>",
                parse_mode="HTML",
            )
            logger.info("[TelegramListener] Order CANCELLED for signal %s", short_id)

    return handle_order


def _make_analyse_handler(
    orchestrator: TradingOrchestrator,
    telegram: TelegramService,
    store: SignalStore,
    allowed_chat_id: str,
):
    async def analyse(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if update.message is None:
            return

        chat_id = str(update.effective_chat.id)

        # Security: only respond to the configured chat
        if allowed_chat_id and chat_id != allowed_chat_id:
            logger.warning("[TelegramListener] Unauthorized /analyse from chat %s", chat_id)
            return

        args = context.args or []

        if not args:
            await update.message.reply_text(HELP_TEXT, parse_mode="HTML")
            return

        # Parse args: SYMBOL TIMEFRAME [pre_session]
        symbol = args[0].upper().strip()
        timeframe = args[1].lower() if len(args) >= 2 else "1h"
        mode = "pre_session" if len(args) >= 3 and "pre" in args[2].lower() else "live"

        if not re.match(r"^[A-Z0-9]{1,20}([=\-/]?[A-Z0-9]{1,10})?$", symbol):
            await update.message.reply_text("❌ Symbole invalide.", parse_mode="HTML")
            return

        mode_label = "🔭 Pre-session outlook" if mode == "pre_session" else "📊 Live analysis"
        await update.message.reply_text(
            f"{mode_label} for <b>{symbol}</b> <code>{timeframe}</code> — fetching data…",
            parse_mode="HTML",
        )

        # Fire and forget — analysis runs in background, result sent as separate message
        asyncio.create_task(
            _run_analysis(
                symbol=symbol,
                timeframe=timeframe,
                mode=mode,
                orchestrator=orchestrator,
                telegram=telegram,
                store=store,
                bot=update.get_bot(),
                chat_id=chat_id,
            )
        )

    return analyse


async def start_telegram_listener(
    settings: Settings,
    orchestrator: TradingOrchestrator,
    telegram: TelegramService,
    store: SignalStore,
) -> None:
    """
    Start the Telegram bot polling loop.
    Designed to run as a long-lived asyncio task.
    """
    if not settings.telegram_bot_token:
        logger.info("[TelegramListener] No bot token — command listener disabled")
        return

    logger.info("[TelegramListener] Starting polling for /analyse commands…")

    app = (
        Application.builder()
        .token(settings.telegram_bot_token)
        .build()
    )

    analyse_handler = _make_analyse_handler(
        orchestrator=orchestrator,
        telegram=telegram,
        store=store,
        allowed_chat_id=settings.telegram_chat_id,
    )
    app.add_handler(CommandHandler("analyse", analyse_handler))
    app.add_handler(CallbackQueryHandler(_make_callback_handler(settings.telegram_chat_id)))

    # Start polling in non-blocking mode
    await app.initialize()
    await app.start()
    await app.updater.start_polling(drop_pending_updates=True)

    logger.info("[TelegramListener] Ready — send /analyse in Telegram to trigger analysis")

    # Keep alive — this task runs indefinitely alongside FastAPI
    try:
        while True:
            await asyncio.sleep(60)
    except asyncio.CancelledError:
        logger.info("[TelegramListener] Shutting down…")
    finally:
        await app.updater.stop()
        await app.stop()
        await app.shutdown()
