"""
BaseBroker — interface abstraite que chaque broker doit implémenter.

Pour passer au live, créez un nouveau fichier (ex: services/binance_broker.py)
qui hérite de BaseBroker et implémente les 3 méthodes abstraites.
Ensuite, changez get_broker() dans api/dependencies.py pour retourner votre nouveau broker.
C'est tout.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from models.order import Position
from models.signal import TradingSignal


class BaseBroker(ABC):
    name: str = "base"

    @abstractmethod
    async def place_order(self, signal: TradingSignal) -> Position:
        """Place un ordre basé sur un signal. Retourne la Position créée."""
        ...

    @abstractmethod
    async def close_position(self, position: Position, close_price: float, reason: str) -> Position:
        """
        Ferme une position.
        reason: "TP1" | "TP2" | "SL"
        Retourne la Position mise à jour avec P&L calculé.
        """
        ...

    @abstractmethod
    async def get_current_price(self, symbol: str, exchange: str) -> float:
        """Retourne le prix actuel du marché pour un symbole."""
        ...
