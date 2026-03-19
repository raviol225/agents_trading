from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Claude CLI
    claude_cmd: str = "claude"
    git_bash_path: str = "C:\\Windows\\System32\\bash.exe"
    claude_timeout: int = 60  # seconds per agent call

    # Telegram
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # Webhook auth
    webhook_secret: str = "change-me"
    api_key: str = ""                        # for /analysis/manual (empty = open)
    enforce_tv_ips: bool = False             # only accept TradingView server IPs

    # Security
    max_body_size_mb: int = 5                # max request body in MB
    allowed_hosts: str = "*"                 # comma-separated hostnames, * = all
    rate_limit_per_ip: int = 30              # max requests per IP per 60s
    rate_limit_global: int = 200             # max total requests per 60s

    # Risk
    max_risk_pct: float = 1.0
    default_risk_reward: float = 2.0
    min_risk_reward: float = 1.5
    atr_stop_multiplier: float = 1.5
    default_account_balance: float = 10000.0

    # Agent thresholds
    min_agent_consensus: int = 4
    min_weighted_confidence: float = 0.55

    # Auto-execution
    auto_trade_enabled: bool = False          # set to true in .env to enable
    auto_trade_min_confidence: float = 0.85  # confidence threshold for auto-execution (0.0–1.0)

    # Position monitor
    position_monitor_interval: int = 30      # seconds between SL/TP checks
    positions_file: str = "positions.json"   # set to "" to disable persistence

    # Screenshot (auto-capture TradingView chart)
    screenshot_enabled: bool = False
    screenshot_monitor: int = 1          # 1 = primary monitor
    screenshot_region: str = ""          # "left,top,width,height" or empty for full monitor

    # Storage
    signal_history_size: int = 100
    persist_signals: bool = True
    signals_file: str = "signals.json"

    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "INFO"
    docs_enabled: bool = False  # set to true in .env to expose /docs locally


@lru_cache
def get_settings() -> Settings:
    return Settings()
