from functools import lru_cache
from config import Settings, get_settings
from services.orchestrator import TradingOrchestrator
from services.telegram_service import TelegramService
from services.base_broker import BaseBroker
from services.paper_broker import PaperBroker
from services.auto_executor import AutoExecutor
from storage.signal_store import SignalStore
from storage.position_store import PositionStore


@lru_cache
def get_orchestrator() -> TradingOrchestrator:
    return TradingOrchestrator(get_settings())


@lru_cache
def get_telegram() -> TelegramService:
    return TelegramService(get_settings())


@lru_cache
def get_position_store() -> PositionStore:
    s = get_settings()
    path = s.positions_file if s.positions_file else None
    return PositionStore(persist_path=path)


@lru_cache
def get_broker() -> BaseBroker:
    """
    ══════════════════════════════════════════════════════════════════
    Pour passer au live, remplacez PaperBroker par votre broker ici.

    Exemple Binance :
        from services.binance_broker import BinanceBroker
        return BinanceBroker(get_settings())

    Exemple CCXT :
        from services.ccxt_broker import CcxtBroker
        return CcxtBroker(get_settings(), exchange="binance")
    ══════════════════════════════════════════════════════════════════
    """
    return PaperBroker(store=get_position_store())


@lru_cache
def get_auto_executor() -> AutoExecutor:
    return AutoExecutor(settings=get_settings(), broker=get_broker())


@lru_cache
def get_store() -> SignalStore:
    s = get_settings()
    path = s.signals_file if s.persist_signals else None
    return SignalStore(max_size=s.signal_history_size, persist_path=path)
