"""
Binance Futures Trading Bot
============================
A production-ready Python trading bot for Binance Futures Testnet
with an interactive CLI and enhanced UX.
"""

__version__ = "1.0.0"
__author__ = "Trading Bot"

from bot.client import BinanceClient
from bot.orders import OrderManager
from bot.models import OrderRequest, OrderResponse, OrderSide, OrderType, OrderStatus

__all__ = [
    "BinanceClient",
    "OrderManager",
    "OrderRequest",
    "OrderResponse",
    "OrderSide",
    "OrderType",
    "OrderStatus",
]
