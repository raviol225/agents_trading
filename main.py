import asyncio
import logging
import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from config import get_settings
from api.routes.webhook import router as webhook_router
from api.routes.analysis import router as analysis_router
from security.middleware import (
    SecurityHeadersMiddleware,
    BodySizeMiddleware,
    RateLimitMiddleware,
    RequestLoggingMiddleware,
)
from security.rate_limiter import ip_limiter, global_limiter

settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

# ── App ───────────────────────────────────────────────────────────────────────
app = FastAPI(
    title="AI Trading Analysis System",
    version="1.0.0",
    description="7-agent institutional AI trading desk with TradingView integration.",
    docs_url="/docs" if settings.docs_enabled else None,
    redoc_url="/redoc" if settings.docs_enabled else None,
    openapi_url="/openapi.json" if settings.docs_enabled else None,
)

# ── Middleware stack (order matters — outermost first) ────────────────────────

# 1. Request logging (wraps everything to get final status codes)
app.add_middleware(RequestLoggingMiddleware)

# 2. Security headers on every response
app.add_middleware(SecurityHeadersMiddleware)

# 3. Body size guard (before parsing JSON)
app.add_middleware(
    BodySizeMiddleware,
    max_bytes=settings.max_body_size_mb * 1024 * 1024,
)

# 4. Rate limiting
app.add_middleware(RateLimitMiddleware)

# 5. Trusted hosts (prevent host header injection)
allowed = [h.strip() for h in settings.allowed_hosts.split(",") if h.strip()]
if allowed and allowed != ["*"]:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed)

# 6. CORS — restrict to configured hosts, never wildcard
_cors_origins = (
    [h.strip() for h in settings.allowed_hosts.split(",") if h.strip() and h.strip() != "*"]
    if settings.allowed_hosts != "*" else []
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["POST", "GET"],
    allow_headers=["Content-Type", "X-Webhook-Secret", "X-Api-Key"],
)

# ── Routes ────────────────────────────────────────────────────────────────────
app.include_router(webhook_router)
app.include_router(analysis_router)


# ── Custom error handlers (never leak internal details) ───────────────────────
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    # DEBUG TEMPORAIRE — à supprimer après diagnostic
    raw = await request.body()
    logger.warning("422 RAW BODY: %s", raw[:500])
    logger.warning("422 ERRORS: %s", exc.errors())
    return JSONResponse(status_code=422, content={"detail": exc.errors()})


@app.exception_handler(Exception)
async def generic_exception_handler(request, exc):
    logger.error("Unhandled exception on %s: %s", request.url.path, exc, exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


# ── Health endpoint (no auth required) ───────────────────────────────────────
@app.get("/health", tags=["System"], include_in_schema=False)
async def health():
    from storage.signal_store import SignalStore
    from api.dependencies import get_store
    store: SignalStore = get_store()
    return {
        "status": "ok",
        "telegram_enabled": bool(settings.telegram_bot_token and settings.telegram_chat_id),
        "screenshot_enabled": settings.screenshot_enabled,
        "signals_stored": store.count(),
    }


# ── Background task: periodic rate limiter cleanup ────────────────────────────
@app.on_event("startup")
async def start_background_tasks():
    async def cleanup_loop():
        while True:
            await asyncio.sleep(300)  # every 5 minutes
            await ip_limiter.cleanup_old_keys()
            await global_limiter.cleanup_old_keys()

    asyncio.create_task(cleanup_loop())

    # Start Telegram command listener (/analyse command)
    from services.telegram_listener import start_telegram_listener
    from services.position_monitor import start_position_monitor
    from api.dependencies import get_orchestrator, get_telegram, get_store, get_broker, get_position_store
    asyncio.create_task(
        start_telegram_listener(
            settings=settings,
            orchestrator=get_orchestrator(),
            telegram=get_telegram(),
            store=get_store(),
        )
    )

    # Start position monitor (checks SL/TP on open positions)
    asyncio.create_task(
        start_position_monitor(
            settings=settings,
            broker=get_broker(),
            store=get_position_store(),
            telegram=get_telegram(),
        )
    )

    # Warn loudly if running with insecure defaults
    if settings.webhook_secret in ("", "change-me", "change-me-to-a-strong-secret"):
        logger.warning("⚠️  WEBHOOK_SECRET is not set — webhook authentication is DISABLED")
    if not settings.telegram_bot_token:
        logger.warning("⚠️  TELEGRAM_BOT_TOKEN not configured — notifications disabled")

    logger.info("AI Trading Desk started — security middleware active")


if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        reload=False,           # never reload in production
        log_level=settings.log_level.lower(),
        server_header=False,    # don't expose "server: uvicorn"
        # Timeouts to prevent slow-loris attacks
        timeout_keep_alive=30,
        timeout_graceful_shutdown=10,
    )
