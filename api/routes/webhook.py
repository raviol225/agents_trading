import asyncio
import json
import logging
from fastapi import APIRouter, Depends, Request, HTTPException

from models.webhook import TradingViewWebhookPayload
from models.signal import TradingSignal
from services.orchestrator import TradingOrchestrator
from services.telegram_service import TelegramService
from services.auto_executor import AutoExecutor
from storage.signal_store import SignalStore
from api.dependencies import get_orchestrator, get_telegram, get_store, get_auto_executor
from security.auth import require_webhook_secret
from security.rate_limiter import webhook_ip_limiter

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhook", tags=["TradingView Webhook"])


@router.post(
    "/tradingview",
    response_model=TradingSignal,
    summary="Receive TradingView alert and run full analysis",
    dependencies=[Depends(require_webhook_secret)],
)
async def receive_tradingview_webhook(
    request: Request,
    orchestrator: TradingOrchestrator = Depends(get_orchestrator),
    telegram: TelegramService = Depends(get_telegram),
    store: SignalStore = Depends(get_store),
    auto_executor: AutoExecutor = Depends(get_auto_executor),
) -> TradingSignal:
    # Extra rate limit specifically for webhook endpoint (1 per bar close is enough)
    ip = request.headers.get("X-Forwarded-For", request.client.host if request.client else "unknown")
    ip = ip.split(",")[0].strip()
    allowed, retry = await webhook_ip_limiter.is_allowed(ip)
    if not allowed:
        logger.warning("Webhook rate limit hit from %s", ip)
        raise HTTPException(
            status_code=429,
            detail="Too many webhook requests",
            headers={"Retry-After": str(retry)},
        )

    # Parse body manually — TradingView sends text/plain instead of application/json
    raw = await request.body()
    try:
        payload = TradingViewWebhookPayload.model_validate(json.loads(raw))
    except (json.JSONDecodeError, ValueError) as e:
        logger.warning("Invalid webhook payload from %s: %s", ip, e)
        raise HTTPException(status_code=422, detail="Invalid payload")

    signal = await orchestrator.run(payload)
    await store.save(signal)

    if auto_executor.should_auto_execute(signal):
        # High-confidence signal — execute automatically and notify (no action buttons)
        async def _execute_and_notify():
            success, position = await auto_executor.execute(signal)
            await telegram.send_auto_executed_signal(signal, success, position)
        asyncio.create_task(_execute_and_notify())
    else:
        # Normal flow — send signal with action buttons for manual decision
        asyncio.create_task(telegram.send_signal(signal))

    return signal
