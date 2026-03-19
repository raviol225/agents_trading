"""
Security middleware stack applied to every request.

Layer 1 — Size guard:        rejects payloads > MAX_BODY_SIZE before parsing
Layer 2 — Security headers:  hides stack info, enables browser protections
Layer 3 — Rate limiting:     per-IP + global sliding window
Layer 4 — Trusted hosts:     rejects requests with unexpected Host headers
"""
from __future__ import annotations
import logging
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

from config import Settings
from security.rate_limiter import ip_limiter, global_limiter

logger = logging.getLogger(__name__)

# Headers that reveal your stack — always remove
_REMOVE_HEADERS = {"server", "x-powered-by", "x-aspnet-version"}

# Security headers added to every response
_SECURITY_HEADERS = {
    "X-Content-Type-Options":    "nosniff",
    "X-Frame-Options":            "DENY",
    "X-XSS-Protection":           "1; mode=block",
    "Referrer-Policy":            "no-referrer",
    "Permissions-Policy":         "geolocation=(), microphone=(), camera=()",
    "Cache-Control":              "no-store",
}


# IPs of known reverse proxies trusted to set X-Forwarded-For correctly.
# ngrok forwards requests via loopback. Add your VPS/load balancer IPs if needed.
_TRUSTED_PROXIES = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}


def _get_client_ip(request: Request) -> str:
    """
    Extract real client IP.
    Only trusts X-Forwarded-For when the direct connection comes from a known proxy.
    This prevents IP spoofing via a forged X-Forwarded-For header.
    """
    direct_ip = request.client.host if request.client else "unknown"
    if direct_ip in _TRUSTED_PROXIES:
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return direct_ip


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Adds security headers and removes stack-revealing headers."""

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)

        # Remove revealing headers
        for h in _REMOVE_HEADERS:
            if h in response.headers:
                del response.headers[h]

        # Add security headers
        for k, v in _SECURITY_HEADERS.items():
            response.headers[k] = v

        # HSTS only over HTTPS (ngrok provides HTTPS)
        if request.url.scheme == "https" or request.headers.get("X-Forwarded-Proto") == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        return response


class BodySizeMiddleware(BaseHTTPMiddleware):
    """Rejects requests larger than MAX_BODY_SIZE to prevent memory exhaustion."""

    def __init__(self, app: ASGIApp, max_bytes: int = 5 * 1024 * 1024) -> None:
        super().__init__(app)
        self._max = max_bytes

    async def dispatch(self, request: Request, call_next) -> Response:
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > self._max:
                    logger.warning(
                        "Request rejected: payload too large (%s bytes) from %s",
                        content_length,
                        _get_client_ip(request),
                    )
                    return JSONResponse(
                        {"detail": "Payload too large"},
                        status_code=413,
                    )
            except ValueError:
                pass
        return await call_next(request)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-IP and global rate limiting."""

    async def dispatch(self, request: Request, call_next) -> Response:
        # Skip rate limiting for health check
        if request.url.path == "/health":
            return await call_next(request)

        ip = _get_client_ip(request)

        # Global limiter first (cheapest check)
        allowed, retry = await global_limiter.is_allowed("global")
        if not allowed:
            logger.warning("Global rate limit hit from %s", ip)
            return JSONResponse(
                {"detail": "Too many requests — server busy"},
                status_code=429,
                headers={"Retry-After": str(retry)},
            )

        # Per-IP limiter
        allowed, retry = await ip_limiter.is_allowed(ip)
        if not allowed:
            logger.warning("IP rate limit hit: %s", ip)
            return JSONResponse(
                {"detail": "Too many requests from your IP"},
                status_code=429,
                headers={"Retry-After": str(retry)},
            )

        return await call_next(request)


class TrustedHostMiddleware(BaseHTTPMiddleware):
    """
    Only accepts requests whose Host header matches the allowed list.
    Prevents HTTP host header injection attacks.
    """

    def __init__(self, app: ASGIApp, allowed_hosts: list[str]) -> None:
        super().__init__(app)
        # Normalise: lowercase, strip port
        self._allowed = {h.lower().split(":")[0] for h in allowed_hosts}

    async def dispatch(self, request: Request, call_next) -> Response:
        # Allow all if no hosts configured (dev mode)
        if not self._allowed or "*" in self._allowed:
            return await call_next(request)

        host = request.headers.get("host", "").lower().split(":")[0]
        if host not in self._allowed:
            logger.warning("Rejected request with unknown Host header: %s", host)
            return JSONResponse({"detail": "Invalid host"}, status_code=400)

        return await call_next(request)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """
    Logs every request with method, path, status, duration, and IP.
    Sanitises sensitive headers so secrets never appear in logs.
    """

    _SENSITIVE_HEADERS = {"x-webhook-secret", "authorization", "x-api-key"}

    async def dispatch(self, request: Request, call_next) -> Response:
        start = time.monotonic()
        ip = _get_client_ip(request)

        # Sanitise headers for logging
        safe_headers = {
            k: ("***" if k.lower() in self._SENSITIVE_HEADERS else v)
            for k, v in request.headers.items()
        }

        response = await call_next(request)
        duration_ms = (time.monotonic() - start) * 1000

        log_level = logging.WARNING if response.status_code >= 400 else logging.DEBUG
        logger.log(
            log_level,
            "%s %s %d %.0fms [%s]",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
            ip,
        )
        return response
