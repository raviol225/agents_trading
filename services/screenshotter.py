"""
Auto-captures TradingView chart screenshot from your screen.
Runs locally — no TradingView API needed.
Just keep TradingView open and visible on your monitor.
"""
from __future__ import annotations
import asyncio
import base64
import logging
from io import BytesIO
from typing import Optional

from config import Settings

logger = logging.getLogger(__name__)


class Screenshotter:
    """
    Captures a screenshot of your TradingView chart automatically.

    Config (in .env):
        SCREENSHOT_ENABLED=true
        SCREENSHOT_MONITOR=1          # 1 = primary, 2 = secondary, etc.
        SCREENSHOT_REGION=            # optional: "left,top,width,height" in pixels
                                      # e.g. "0,0,1920,1080"
                                      # leave empty to capture full monitor
    """

    def __init__(self, settings: Settings) -> None:
        self._enabled = settings.screenshot_enabled
        self._monitor = settings.screenshot_monitor
        self._region = self._parse_region(settings.screenshot_region)

        if self._enabled:
            logger.info(
                "Screenshotter enabled — monitor=%d region=%s",
                self._monitor,
                self._region or "full",
            )

    def _parse_region(self, raw: str) -> Optional[dict]:
        """Parse 'left,top,width,height' → mss monitor dict"""
        if not raw or not raw.strip():
            return None
        try:
            parts = [int(x.strip()) for x in raw.split(",")]
            if len(parts) == 4:
                return {"left": parts[0], "top": parts[1],
                        "width": parts[2], "height": parts[3]}
        except ValueError:
            pass
        logger.warning("Invalid SCREENSHOT_REGION '%s' — using full monitor", raw)
        return None

    async def capture(self) -> Optional[str]:
        """
        Returns base64-encoded PNG string, or None if disabled/failed.
        Runs in a thread to avoid blocking the async event loop.
        """
        if not self._enabled:
            return None
        return await asyncio.to_thread(self._capture_sync)

    def _capture_sync(self) -> Optional[str]:
        try:
            import mss
            from PIL import Image

            with mss.mss() as sct:
                if self._region:
                    monitor = self._region
                else:
                    # sct.monitors[0] = all monitors combined
                    # sct.monitors[1] = first monitor, [2] = second, etc.
                    idx = min(self._monitor, len(sct.monitors) - 1)
                    monitor = sct.monitors[idx]

                raw = sct.grab(monitor)
                img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

                # Resize to max 1600px wide to keep payload manageable
                max_w = 1600
                if img.width > max_w:
                    ratio = max_w / img.width
                    img = img.resize(
                        (max_w, int(img.height * ratio)),
                        Image.LANCZOS,
                    )

                buf = BytesIO()
                img.save(buf, format="PNG", optimize=True)
                encoded = base64.b64encode(buf.getvalue()).decode()
                logger.info(
                    "Screenshot captured: %dx%d → %d KB",
                    img.width, img.height, len(encoded) // 1024,
                )
                return encoded

        except ImportError:
            logger.warning("mss or Pillow not installed — screenshot disabled. Run: pip install mss Pillow")
            return None
        except Exception as exc:
            logger.error("Screenshot failed: %s", exc)
            return None
