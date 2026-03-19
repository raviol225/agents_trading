"""
Auto-detects asset class, trading session, and market conditions
from the payload — no manual configuration needed.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum


class AssetClass(str, Enum):
    CRYPTO  = "crypto"
    FOREX   = "forex"
    INDEX   = "index"
    EQUITY  = "equity"
    COMMODITY = "commodity"
    UNKNOWN = "unknown"


class Session(str, Enum):
    ASIA          = "Asia"
    LONDON        = "London"
    NY            = "New York"
    LONDON_NY     = "London/NY Overlap"   # best for forex
    CRYPTO_24     = "24/7 Crypto"
    PRE_MARKET    = "Pre-market"
    AFTER_HOURS   = "After-hours"
    WEEKEND       = "Weekend"
    UNKNOWN       = "Unknown"


@dataclass
class MarketContext:
    asset_class:   AssetClass
    session:       Session
    utc_hour:      int
    is_weekend:    bool
    weekday:       int          # 0=Mon … 6=Sun
    session_quality: str        # "PRIME", "NORMAL", "AVOID"
    session_notes: str


# ── Symbol classifiers ────────────────────────────────────────────────────────

_CRYPTO_TOKENS = {
    "BTC","ETH","BNB","SOL","XRP","ADA","DOGE","AVAX","DOT","MATIC",
    "LINK","UNI","ATOM","LTC","BCH","FIL","NEAR","APT","ARB","OP",
    "PEPE","SHIB","TRX","TON","SUI","SEI","INJ","TIA","USDT","USDC",
}
_FOREX_CURRENCIES = {"USD","EUR","GBP","JPY","CHF","AUD","NZD","CAD","NOK","SEK","DKK","SGD","HKD","CNH"}
_INDEX_SYMBOLS    = {"SPX","SPY","QQQ","NDX","DJI","DJIA","DAX","FTSE","CAC","NIKKEI","NQ","ES","YM","RTY","VIX"}
_COMMODITY_SYMS   = {"GOLD","XAU","XAUUSD","GC","OIL","CL","BRENT","XAGUSD","AG","NG","WTIC","NATGAS"}


def detect_asset_class(symbol: str, exchange: str) -> AssetClass:
    s = symbol.upper().replace("/", "").replace("-", "").replace("_", "")
    e = exchange.upper()

    # Crypto exchanges
    if e in {"BINANCE","BYBIT","COINBASE","KRAKEN","KUCOIN","OKX","BITFINEX","BITMEX","PHEMEX"}:
        return AssetClass.CRYPTO

    if s in _COMMODITY_SYMS or s.startswith("XAU") or s.startswith("XAG"):
        return AssetClass.COMMODITY

    if s in _INDEX_SYMBOLS:
        return AssetClass.INDEX

    # Crypto: contains known token + (USDT/USDC/BTC/ETH/BUSD/PERP)
    for token in _CRYPTO_TOKENS:
        if s.startswith(token) or s.endswith(token):
            return AssetClass.CRYPTO

    # Forex: 6-char combination of known currencies
    if len(s) == 6:
        base, quote = s[:3], s[3:]
        if base in _FOREX_CURRENCIES and quote in _FOREX_CURRENCIES:
            return AssetClass.FOREX

    # Index futures
    if e in {"CME","CBOT","NYMEX","EUREX","LIFFE"}:
        return AssetClass.INDEX

    return AssetClass.EQUITY


def detect_session(utc_dt: datetime, asset_class: AssetClass) -> Session:
    if asset_class == AssetClass.CRYPTO:
        if utc_dt.weekday() >= 5:
            return Session.WEEKEND
        return Session.CRYPTO_24

    h = utc_dt.hour
    wd = utc_dt.weekday()

    if wd >= 5:
        return Session.WEEKEND

    # Forex / index sessions (UTC)
    # Asia:       00:00 – 08:00
    # London:     08:00 – 13:00
    # London/NY:  13:00 – 17:00   ← prime overlap
    # NY:         17:00 – 21:00
    # After:      21:00 – 00:00
    if 0 <= h < 8:
        return Session.ASIA
    elif 8 <= h < 13:
        return Session.LONDON
    elif 13 <= h < 17:
        return Session.LONDON_NY
    elif 17 <= h < 21:
        return Session.NY
    else:
        return Session.AFTER_HOURS


def session_quality(asset_class: AssetClass, session: Session) -> tuple[str, str]:
    """Returns (quality_label, notes)"""
    if asset_class == AssetClass.CRYPTO:
        if session == Session.WEEKEND:
            return "AVOID", "Weekend crypto: low institutional liquidity, gap risk"
        if session == Session.CRYPTO_24:
            return "PRIME", "Crypto 24/7 — all hours valid"

    if asset_class == AssetClass.FOREX:
        if session == Session.LONDON_NY:
            return "PRIME", "London/NY overlap — highest forex liquidity"
        if session in (Session.LONDON, Session.NY):
            return "NORMAL", f"{session.value} session — good liquidity"
        if session == Session.ASIA:
            return "AVOID", "Asia session — low forex volume, ranging conditions expected"
        if session in (Session.WEEKEND, Session.AFTER_HOURS):
            return "AVOID", "Forex market closed or nearly closed"

    if asset_class in (AssetClass.INDEX, AssetClass.EQUITY):
        if session == Session.LONDON_NY:
            return "PRIME", "US market hours — peak equity/index liquidity"
        if session == Session.NY:
            return "NORMAL", "NY afternoon — moderate liquidity"
        if session == Session.PRE_MARKET:
            return "AVOID", "Pre-market — thin liquidity"
        if session in (Session.WEEKEND, Session.AFTER_HOURS, Session.ASIA):
            return "AVOID", "Market closed or pre-market — no institutional flow"

    return "NORMAL", "Standard conditions"


def build_market_context(symbol: str, exchange: str, ts_ms: int | None) -> MarketContext:
    asset_class = detect_asset_class(symbol, exchange)

    if ts_ms:
        utc_dt = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)
    else:
        utc_dt = datetime.now(timezone.utc)

    session = detect_session(utc_dt, asset_class)
    quality, notes = session_quality(asset_class, session)

    return MarketContext(
        asset_class=asset_class,
        session=session,
        utc_hour=utc_dt.hour,
        is_weekend=(utc_dt.weekday() >= 5),
        weekday=utc_dt.weekday(),
        session_quality=quality,
        session_notes=notes,
    )
