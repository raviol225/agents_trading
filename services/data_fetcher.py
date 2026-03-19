"""
DataFetcher — fetches live OHLC + computes all indicators in pure Python.

Sources:
  - Binance public API  → crypto pairs ending in USDT/BTC/ETH/BNB/BUSD
  - Yahoo Finance REST  → forex (EURUSD=X), indices (^GSPC), stocks, commodities

No extra dependencies — only httpx (already in requirements.txt).
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Optional

import httpx

from models.webhook import OHLCData, IndicatorData, TradingViewWebhookPayload

logger = logging.getLogger(__name__)

# ── Timeframe mapping ──────────────────────────────────────────────────────────

# Normalise user input → (binance_interval, yahoo_interval, tv_label, candles_needed)
_TF_MAP: dict[str, tuple[str, str, str, int]] = {
    "1m":  ("1m",  "1m",  "1",   300),
    "1":   ("1m",  "1m",  "1",   300),
    "5m":  ("5m",  "5m",  "5",   300),
    "5":   ("5m",  "5m",  "5",   300),
    "15m": ("15m", "15m", "15",  300),
    "15":  ("15m", "15m", "15",  300),
    "30m": ("30m", "30m", "30",  300),
    "30":  ("30m", "30m", "30",  300),
    "1h":  ("1h",  "60m", "60",  300),
    "60":  ("1h",  "60m", "60",  300),
    "2h":  ("2h",  "60m", "120", 300),
    "120": ("2h",  "60m", "120", 300),
    "4h":  ("4h",  "60m", "240", 300),
    "240": ("4h",  "60m", "240", 300),
    "1d":  ("1d",  "1d",  "D",   300),
    "d":   ("1d",  "1d",  "D",   300),
    "1w":  ("1w",  "1wk", "W",   200),
    "w":   ("1w",  "1wk", "W",   200),
}


def _normalise_tf(tf: str) -> tuple[str, str, str, int]:
    key = tf.strip().lower()
    result = _TF_MAP.get(key)
    if result is None:
        raise ValueError(
            f"Unknown timeframe '{tf}'. Supported: 1m 5m 15m 30m 1h 2h 4h 1d 1w"
        )
    return result


# ── Source detection ──────────────────────────────────────────────────────────

_CRYPTO_QUOTE_CURRENCIES = {"USDT", "BTC", "ETH", "BNB", "BUSD", "USDC", "DAI"}


def _is_crypto(symbol: str) -> bool:
    sym = symbol.upper().replace("-", "").replace("/", "")
    for q in _CRYPTO_QUOTE_CURRENCIES:
        if sym.endswith(q) and len(sym) > len(q):
            return True
    return False


# ── Pure-Python indicator math ────────────────────────────────────────────────

def _sma(values: list[float], period: int) -> float:
    if len(values) < period:
        return values[-1] if values else 0.0
    return sum(values[-period:]) / period


def _ema(values: list[float], period: int) -> float:
    """Returns the last EMA value for the given series."""
    if not values:
        return 0.0
    k = 2.0 / (period + 1)
    val = sum(values[:period]) / min(period, len(values))
    for v in values[period:]:
        val = v * k + val * (1 - k)
    return val


def _ema_series(values: list[float], period: int) -> list[float]:
    """Returns the full EMA series (same length as input, NaN as 0 for first period-1)."""
    if not values:
        return []
    k = 2.0 / (period + 1)
    result: list[float] = []
    val = sum(values[:period]) / min(period, len(values))
    for i, v in enumerate(values):
        if i < period - 1:
            result.append(0.0)
        elif i == period - 1:
            result.append(val)
        else:
            val = v * k + val * (1 - k)
            result.append(val)
    return result


def _rsi(closes: list[float], period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0))
        losses.append(max(-d, 0))
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_g = (avg_g * (period - 1) + gains[i]) / period
        avg_l = (avg_l * (period - 1) + losses[i]) / period
    if avg_l == 0:
        return 100.0
    return round(100 - 100 / (1 + avg_g / avg_l), 2)


def _atr(highs: list[float], lows: list[float], closes: list[float], period: int = 14) -> float:
    if len(closes) < period + 1:
        return (highs[-1] - lows[-1]) if highs else 0.0
    trs = []
    for i in range(1, len(closes)):
        tr = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        trs.append(tr)
    atr_val = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr_val = (atr_val * (period - 1) + tr) / period
    return round(atr_val, 8)


def _bollinger(closes: list[float], period: int = 20, mult: float = 2.0) -> tuple[float, float, float, float]:
    """Returns (upper, middle, lower, width)."""
    if len(closes) < period:
        mid = closes[-1]
        return mid, mid, mid, 0.0
    window = closes[-period:]
    mid = sum(window) / period
    var = sum((v - mid) ** 2 for v in window) / period
    std = math.sqrt(var)
    upper = mid + mult * std
    lower = mid - mult * std
    width = (upper - lower) / mid if mid > 0 else 0.0
    return round(upper, 8), round(mid, 8), round(lower, 8), round(width, 6)


def _macd(closes: list[float], fast: int = 12, slow: int = 26, signal: int = 9):
    """Returns (macd_line, signal_line, histogram)."""
    if len(closes) < slow + signal:
        return 0.0, 0.0, 0.0
    ema_fast = _ema_series(closes, fast)
    ema_slow = _ema_series(closes, slow)
    macd_line = [f - s for f, s in zip(ema_fast, ema_slow)]
    # Only use macd values where both EMAs are valid
    valid_macd = [m for i, m in enumerate(macd_line) if i >= slow - 1]
    if len(valid_macd) < signal:
        return 0.0, 0.0, 0.0
    sig_val = _ema(valid_macd, signal)
    macd_val = valid_macd[-1]
    hist = macd_val - sig_val
    return round(macd_val, 8), round(sig_val, 8), round(hist, 8)


def _adx(highs: list[float], lows: list[float], closes: list[float], period: int = 14) -> float:
    """Wilder's ADX."""
    if len(closes) < period * 2 + 1:
        return 0.0
    plus_dm_list, minus_dm_list, tr_list = [], [], []
    for i in range(1, len(closes)):
        h_diff = highs[i] - highs[i - 1]
        l_diff = lows[i - 1] - lows[i]
        plus_dm_list.append(h_diff if h_diff > l_diff and h_diff > 0 else 0.0)
        minus_dm_list.append(l_diff if l_diff > h_diff and l_diff > 0 else 0.0)
        tr = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        tr_list.append(tr)

    def wilder_smooth(values: list[float], p: int) -> list[float]:
        result = [sum(values[:p])]
        for v in values[p:]:
            result.append(result[-1] - result[-1] / p + v)
        return result

    smooth_tr = wilder_smooth(tr_list, period)
    smooth_pdm = wilder_smooth(plus_dm_list, period)
    smooth_mdm = wilder_smooth(minus_dm_list, period)

    di_list = []
    for i in range(len(smooth_tr)):
        if smooth_tr[i] == 0:
            di_list.append(0.0)
            continue
        pdi = 100 * smooth_pdm[i] / smooth_tr[i]
        mdi = 100 * smooth_mdm[i] / smooth_tr[i]
        di_sum = pdi + mdi
        dx = 100 * abs(pdi - mdi) / di_sum if di_sum > 0 else 0.0
        di_list.append(dx)

    if len(di_list) < period:
        return 0.0
    adx_val = sum(di_list[:period]) / period
    for dx in di_list[period:]:
        adx_val = (adx_val * (period - 1) + dx) / period
    return round(adx_val, 2)


def _stochastic(highs: list[float], lows: list[float], closes: list[float],
                k_period: int = 14, d_period: int = 3) -> tuple[float, float]:
    if len(closes) < k_period:
        return 50.0, 50.0
    k_values = []
    for i in range(k_period - 1, len(closes)):
        window_h = highs[i - k_period + 1:i + 1]
        window_l = lows[i - k_period + 1:i + 1]
        high_max = max(window_h)
        low_min = min(window_l)
        rng = high_max - low_min
        k = 100 * (closes[i] - low_min) / rng if rng > 0 else 50.0
        k_values.append(k)
    stoch_k = k_values[-1]
    stoch_d = sum(k_values[-d_period:]) / min(d_period, len(k_values))
    return round(stoch_k, 2), round(stoch_d, 2)


# ── Binance fetcher ───────────────────────────────────────────────────────────

async def _fetch_binance(symbol: str, binance_interval: str, limit: int) -> list[list]:
    """Returns list of [open_time, open, high, low, close, volume, ...]."""
    url = "https://api.binance.com/api/v3/klines"
    params = {"symbol": symbol.upper(), "interval": binance_interval, "limit": limit}
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        return resp.json()


# ── Yahoo Finance fetcher ─────────────────────────────────────────────────────

def _yahoo_symbol(symbol: str) -> str:
    """Convert common symbol names to Yahoo Finance tickers."""
    sym = symbol.upper()
    # Forex pairs: EURUSD → EURUSD=X
    known_forex = {
        "EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "NZDUSD",
        "USDCAD", "EURGBP", "EURJPY", "GBPJPY", "XAUUSD", "XAGUSD",
    }
    if sym in known_forex:
        return f"{sym}=X"
    # Commodities
    commodity_map = {
        "XAUUSD": "GC=F", "GOLD": "GC=F",
        "XAGUSD": "SI=F", "SILVER": "SI=F",
        "OIL": "CL=F", "CRUDE": "CL=F", "USOIL": "CL=F",
    }
    if sym in commodity_map:
        return commodity_map[sym]
    # Already a Yahoo symbol (has = or ^)
    return sym


def _yahoo_range(binance_interval: str, limit: int) -> str:
    """Determine Yahoo Finance range parameter from interval and candle count needed."""
    minutes_per_candle = {
        "1m": 1, "5m": 5, "15m": 15, "30m": 30,
        "1h": 60, "2h": 120, "4h": 240, "1d": 1440, "1w": 10080,
    }.get(binance_interval, 60)
    total_minutes = minutes_per_candle * limit
    total_days = total_minutes / 1440
    if total_days <= 5:
        return "5d"
    elif total_days <= 30:
        return "1mo"
    elif total_days <= 90:
        return "3mo"
    elif total_days <= 180:
        return "6mo"
    else:
        return "1y"


async def _fetch_yahoo(symbol: str, binance_interval: str, yahoo_interval: str, limit: int) -> list[list]:
    """Returns same format as Binance: [[open_time_ms, o, h, l, c, vol], ...]."""
    yahoo_sym = _yahoo_symbol(symbol)
    rng = _yahoo_range(binance_interval, limit)
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_sym}"
    params = {"interval": yahoo_interval, "range": rng}
    headers = {"User-Agent": "Mozilla/5.0"}
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(url, params=params, headers=headers)
        resp.raise_for_status()
        data = resp.json()

    result_data = data["chart"]["result"][0]
    timestamps = result_data["timestamp"]
    quote = result_data["indicators"]["quote"][0]
    opens  = quote.get("open", [])
    highs  = quote.get("high", [])
    lows   = quote.get("low", [])
    closes = quote.get("close", [])
    volumes = quote.get("volume", [])

    candles = []
    for i, ts in enumerate(timestamps):
        o = opens[i] if i < len(opens) and opens[i] is not None else None
        h = highs[i] if i < len(highs) and highs[i] is not None else None
        l = lows[i] if i < len(lows) and lows[i] is not None else None
        c = closes[i] if i < len(closes) and closes[i] is not None else None
        v = volumes[i] if i < len(volumes) and volumes[i] is not None else 0
        if None not in (o, h, l, c):
            candles.append([ts * 1000, o, h, l, c, v])

    # Keep last `limit` candles
    return candles[-limit:]


# ── Main public interface ─────────────────────────────────────────────────────

async def fetch_payload(
    symbol: str,
    timeframe: str,
    analysis_mode: str = "live",
) -> TradingViewWebhookPayload:
    """
    Fetch live OHLC data + compute indicators, return a ready-to-analyse payload.

    Args:
        symbol:        e.g. "BTCUSDT", "EURUSD", "SPY", "^GSPC"
        timeframe:     e.g. "1h", "4h", "1d", "15m"
        analysis_mode: "live" or "pre_session"
    """
    binance_iv, yahoo_iv, tv_label, limit = _normalise_tf(timeframe)

    is_crypto = _is_crypto(symbol)
    logger.info("Fetching %s %s from %s", symbol, timeframe, "Binance" if is_crypto else "Yahoo")

    # ── Fetch raw candles ──────────────────────────────────────────────────────
    try:
        if is_crypto:
            raw = await _fetch_binance(symbol, binance_iv, limit)
        else:
            raw = await _fetch_yahoo(symbol, binance_iv, yahoo_iv, limit)
    except httpx.HTTPStatusError as e:
        if not is_crypto:
            raise
        # Binance failed → maybe it's a Yahoo symbol accidentally detected as crypto
        logger.warning("Binance fetch failed (%s) — retrying with Yahoo Finance", e)
        raw = await _fetch_yahoo(symbol, binance_iv, yahoo_iv, limit)

    if len(raw) < 30:
        raise ValueError(f"Not enough candles returned ({len(raw)}) for {symbol} {timeframe}")

    # ── Parse OHLC lists ───────────────────────────────────────────────────────
    opens   = [float(c[1]) for c in raw]
    highs   = [float(c[2]) for c in raw]
    lows    = [float(c[3]) for c in raw]
    closes  = [float(c[4]) for c in raw]
    volumes = [float(c[5]) for c in raw]
    timestamps = [int(c[0]) for c in raw]  # ms

    # Current (last completed candle) and previous
    cur_ts  = timestamps[-2]   # -1 is current forming candle, -2 is last closed
    cur_o   = opens[-2];   cur_h = highs[-2];  cur_l = lows[-2];  cur_c = closes[-2]
    cur_v   = volumes[-2]
    prev_o  = opens[-3];   prev_h = highs[-3]; prev_l = lows[-3]; prev_c = closes[-3]

    # ── Compute indicators on the closed-candle history (all but last forming bar) ─
    h = highs[:-1];  l = lows[:-1];  c = closes[:-1];  v = volumes[:-1]

    ema20  = _ema(c, 20)
    ema50  = _ema(c, 50)
    ema200 = _ema(c, 200)
    rsi_val = _rsi(c, 14)
    atr_val = _atr(h, l, c, 14)
    bb_upper, bb_mid, bb_lower, bb_width = _bollinger(c, 20, 2.0)
    macd_val, macd_sig, macd_hist = _macd(c)
    adx_val = _adx(h, l, c, 14)
    stoch_k, stoch_d = _stochastic(h, l, c, 14, 3)
    vol_sma = _sma(v, 20)

    # Detect exchange
    if is_crypto:
        exchange = "BINANCE"
    else:
        sym_upper = symbol.upper()
        if any(x in sym_upper for x in ["=X", "=F", "FOREX", "USD", "EUR", "GBP", "JPY"]):
            exchange = "FOREX"
        elif sym_upper.startswith("^"):
            exchange = "INDEX"
        else:
            exchange = "EQUITY"

    return TradingViewWebhookPayload(
        symbol=symbol.upper(),
        exchange=exchange,
        timeframe=tv_label,
        analysis_mode=analysis_mode,
        current=OHLCData(
            open=cur_o, high=cur_h, low=cur_l, close=cur_c,
            volume=cur_v, timestamp=cur_ts,
        ),
        previous=OHLCData(
            open=prev_o, high=prev_h, low=prev_l, close=prev_c,
        ),
        indicators=IndicatorData(
            rsi=rsi_val,
            macd=macd_val,
            macd_signal=macd_sig,
            macd_histogram=macd_hist,
            bb_upper=bb_upper,
            bb_middle=bb_mid,
            bb_lower=bb_lower,
            bb_width=bb_width,
            atr=atr_val,
            ema_20=ema20,
            ema_50=ema50,
            ema_200=ema200,
            adx=adx_val,
            stoch_k=stoch_k,
            stoch_d=stoch_d,
            volume_sma=vol_sma if vol_sma > 0 else None,
        ),
    )
