"""
Order management for the trading bot.

Provides a high-level interface for placing and tracking orders.
Wraps the BinanceClient with validation, logging, and session history.
"""

import logging
from typing import List, Optional
from datetime import datetime

from bot.client import BinanceClient, BinanceAPIError
from bot.models import OrderRequest, OrderResponse
from bot.validators import validate_order
from bot.logging_config import get_logger


class OrderManager:
    """
    High-level order management interface.

    Combines validation, API calls, and session tracking into
    a clean interface for the CLI to consume.

    Usage:
        manager = OrderManager(client)
        response = manager.place_order(order_request)
        history = manager.get_session_history()
    """

    def __init__(self, client: BinanceClient):
        """
        Initialize the order manager.

        Args:
            client: Configured BinanceClient instance.
        """
        self.client = client
        self.logger = get_logger()
        self._session_history: List[dict] = []

    def place_order(self, order: OrderRequest) -> OrderResponse:
        """
        Validate and place an order on Binance Futures.

        Flow:
          1. Fetch exchange info (cached)
          2. Validate all inputs
          3. Place order via API
          4. Log and store result in session history

        Args:
            order: OrderRequest with all parameters.

        Returns:
            OrderResponse with execution details.

        Raises:
            ValueError: If input validation fails.
            BinanceAPIError: If Binance rejects the order.
        """
        self.logger.info(
            f"User Input: symbol={order.symbol}, side={order.side}, "
            f"type={order.order_type}, qty={order.quantity}"
            + (f", price={order.price}" if order.price else "")
        )

        # Step 1: Validate inputs
        self.logger.debug("Validating inputs...")
        exchange_info = self.client.get_exchange_info()
        errors = validate_order(order, exchange_info)

        if errors:
            error_msg = "; ".join(errors)
            self.logger.error(f"Validation failed: {error_msg}")
            raise ValueError(error_msg)

        self.logger.debug("Inputs validated successfully")

        # Step 2: Place order
        self.logger.info("Sending API request to Binance")
        response = self.client.place_order(order)

        # Step 3: Record in session history
        self._session_history.append({
            "timestamp": datetime.now().isoformat(),
            "request": {
                "symbol": order.symbol,
                "side": str(order.side),
                "type": str(order.order_type),
                "quantity": order.quantity,
                "price": order.price,
            },
            "response": {
                "order_id": response.order_id,
                "status": response.status,
                "executed_qty": response.executed_qty,
                "avg_price": response.avg_price,
                "commission": response.commission,
            },
        })

        return response

    def get_order_history(self, symbol: str, limit: int = 20) -> List[OrderResponse]:
        """
        Fetch order history for a symbol from Binance.

        Args:
            symbol: Trading pair (e.g., BTCUSDT).
            limit: Maximum number of orders to fetch.

        Returns:
            List of OrderResponse objects.
        """
        self.logger.info(f"Fetching order history for {symbol} (limit={limit})")
        try:
            orders = self.client.get_all_orders(symbol, limit=limit)
            return [OrderResponse.from_api_response(o) for o in orders]
        except BinanceAPIError as e:
            self.logger.error(f"Failed to fetch order history: {e}")
            return []

    def get_session_history(self) -> List[dict]:
        """
        Get all orders placed during the current session.

        Returns:
            List of order history dicts with request/response details.
        """
        return self._session_history.copy()

    def get_account_balance(self) -> List[dict]:
        """
        Fetch account balances with non-zero amounts.

        Returns:
            List of balance dicts with asset, balance, and available balance.
        """
        self.logger.info("Fetching account balance...")
        try:
            balances = self.client.get_balance()
            # Filter to non-zero balances
            non_zero = [
                {
                    "asset": b.get("asset", ""),
                    "balance": float(b.get("balance", 0)),
                    "available": float(b.get("availableBalance", 0) or b.get("withdrawAvailable", 0)),
                    "unrealized_pnl": float(b.get("crossUnPnl", 0)),
                }
                for b in balances
                if float(b.get("balance", 0)) != 0
            ]
            return non_zero
        except BinanceAPIError as e:
            self.logger.error(f"Failed to fetch balance: {e}")
            return []

    def get_current_price(self, symbol: str) -> Optional[float]:
        """
        Get the current market price for a symbol.

        Args:
            symbol: Trading pair (e.g., BTCUSDT).

        Returns:
            Current price as float, or None on error.
        """
        try:
            ticker = self.client.get_ticker_price(symbol)
            return float(ticker.get("price", 0))
        except (BinanceAPIError, Exception) as e:
            self.logger.warning(f"Could not fetch price for {symbol}: {e}")
            return None
