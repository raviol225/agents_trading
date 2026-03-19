"""
Authentication helpers used in route handlers.

- Webhook secret:  constant-time comparison (prevents timing attacks)
- API key:         for /analysis/manual endpoint
- IP allowlist:    optional TradingView IP whitelist
"""
from __future__ import annotations
import hmac
import logging
from typing import Optional

from typing import Optional
from fastapi import Depends, Header, HTTPException, Request
from fastapi.security import APIKeyHeader

_api_key_scheme = APIKeyHeader(name="X-Api-Key", auto_error=False)

from config import Settings, get_settings

logger = logging.getLogger(__name__)

# Known TradingView webhook source IPs (AWS us-west-2)
# https://www.tradingview.com/support/solutions/43000529348/
TRADINGVIEW_IPS = {
    "52.89.214.238",
    "34.212.75.30",
    "54.218.53.128",
    "52.32.178.7",
}


def _get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def verify_webhook_secret(
    provided: str,
    expected: str,
) -> bool:
    """
    Constant-time comparison — prevents timing attacks where an attacker
    could guess the secret character by character by measuring response time.
    """
    if not expected or expected == "change-me":
        # Dev mode: skip verification
        return True
    if not provided:
        return False
    return hmac.compare_digest(
        provided.encode("utf-8"),
        expected.encode("utf-8"),
    )


def verify_api_key(
    provided: str,
    expected: str,
) -> bool:
    """Same constant-time check for the manual analysis API key."""
    if not expected:
        return True  # not configured — endpoint is open
    if not provided:
        return False
    return hmac.compare_digest(
        provided.encode("utf-8"),
        expected.encode("utf-8"),
    )


def check_tradingview_ip(request: Request, settings: Settings) -> None:
    """
    Optionally enforce that webhook requests come from TradingView IPs.
    Only active when ENFORCE_TV_IPS=true in .env.
    """
    if not settings.enforce_tv_ips:
        return

    ip = _get_client_ip(request)
    if ip not in TRADINGVIEW_IPS:
        logger.warning("Webhook rejected from non-TradingView IP: %s", ip)
        raise HTTPException(
            status_code=403,
            detail="Forbidden: requests must originate from TradingView servers",
        )


# ── FastAPI dependency factories ─────────────────────────────────────────────

def require_webhook_secret(
    request: Request,
    x_webhook_secret: str = Header(default="", alias="X-Webhook-Secret"),
    settings: Settings = None,
) -> None:
    """FastAPI dependency: validates X-Webhook-Secret header."""
    if settings is None:
        settings = get_settings()

    if not verify_webhook_secret(x_webhook_secret, settings.webhook_secret):
        logger.warning(
            "Invalid webhook secret from %s", _get_client_ip(request)
        )
        # Generic error — don't reveal what was wrong
        raise HTTPException(status_code=401, detail="Unauthorized")

    if settings.enforce_tv_ips:
        check_tradingview_ip(request, settings)


def require_api_key(
    request: Request,
    x_api_key: Optional[str] = Depends(_api_key_scheme),
    settings: Settings = None,
) -> None:
    """FastAPI dependency: validates X-Api-Key header for manual endpoint."""
    if settings is None:
        settings = get_settings()

    if not verify_api_key(x_api_key or "", settings.api_key):
        logger.warning(
            "Invalid API key from %s", _get_client_ip(request)
        )
        raise HTTPException(status_code=401, detail="Unauthorized")
