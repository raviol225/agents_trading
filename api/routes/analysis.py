import asyncio
import logging
from typing import Optional, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator
import re

from models.webhook import TradingViewWebhookPayload
from models.signal import TradingSignal
from services.orchestrator import TradingOrchestrator
from services.telegram_service import TelegramService
from storage.signal_store import SignalStore
from api.dependencies import get_orchestrator, get_telegram, get_store
from security.auth import require_api_key

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/analysis", tags=["Analysis"])


class OnDemandRequest(BaseModel):
    symbol: str
    timeframe: str = "1H"
    mode: Literal["live", "pre_session"] = "live"
    notify: bool = True

    @field_validator("symbol")
    @classmethod
    def validate_symbol(cls, v: str) -> str:
        v = v.upper().strip()
        if not re.match(r"^[A-Z0-9]{1,20}([=\-/]?[A-Z0-9]{1,10})?$", v):
            raise ValueError("Invalid symbol format")
        return v

    @field_validator("timeframe")
    @classmethod
    def validate_timeframe(cls, v: str) -> str:
        allowed = {"1m", "5m", "15m", "30m", "1h", "2h", "4h", "1d", "1w",
                   "1", "5", "15", "30", "60", "120", "240", "D", "W"}
        if v.upper() not in {x.upper() for x in allowed}:
            raise ValueError(f"Invalid timeframe. Allowed: {', '.join(sorted(allowed))}")
        return v.upper()


@router.post(
    "/manual",
    response_model=TradingSignal,
    summary="Trigger manual analysis",
    dependencies=[Depends(require_api_key)],
)
async def manual_analysis(
    payload: TradingViewWebhookPayload,
    notify: bool = True,
    orchestrator: TradingOrchestrator = Depends(get_orchestrator),
    telegram: TelegramService = Depends(get_telegram),
    store: SignalStore = Depends(get_store),
) -> TradingSignal:
    signal = await orchestrator.run(payload)
    await store.save(signal)
    if notify:
        asyncio.create_task(telegram.send_signal(signal))
    return signal


@router.post(
    "/on-demand",
    response_model=TradingSignal,
    summary="On-demand analysis — auto-fetches live data, no payload needed",
    dependencies=[Depends(require_api_key)],
)
async def on_demand_analysis(
    req: OnDemandRequest,
    orchestrator: TradingOrchestrator = Depends(get_orchestrator),
    telegram: TelegramService = Depends(get_telegram),
    store: SignalStore = Depends(get_store),
) -> TradingSignal:
    from services.data_fetcher import fetch_payload
    try:
        payload = await fetch_payload(req.symbol, req.timeframe, req.mode)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error("Data fetch failed for %s %s: %s", req.symbol, req.timeframe, e)
        raise HTTPException(status_code=502, detail="Data fetch failed — check server logs")

    signal = await orchestrator.run(payload)
    await store.save(signal)
    if req.notify:
        asyncio.create_task(telegram.send_signal(signal))
    return signal


@router.get(
    "/history",
    response_model=list[TradingSignal],
    summary="Get recent signals",
    dependencies=[Depends(require_api_key)],
)
async def get_history(
    limit: int = 20,
    symbol: Optional[str] = None,
    store: SignalStore = Depends(get_store),
) -> list[TradingSignal]:
    return store.get_all(limit=limit, symbol=symbol)


@router.get(
    "/history/{signal_id}",
    response_model=TradingSignal,
    summary="Get a specific signal by ID",
    dependencies=[Depends(require_api_key)],
)
async def get_signal(
    signal_id: str,
    store: SignalStore = Depends(get_store),
) -> TradingSignal:
    signal = store.get_by_id(signal_id)
    if not signal:
        raise HTTPException(status_code=404, detail="Signal not found")
    return signal
