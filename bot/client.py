"""
Binance Futures API Client.

Handles all HTTP communication with the Binance Futures API including:
  - HMAC-SHA256 request signing
  - Retry logic with exponential backoff
  - Rate limit awareness
  - Exchange info caching

Testnet URL: https://testnet.binancefuture.com
"""

import hashlib
import hmac
import time
import logging
from typing import Any, Optional
from urllib.parse import urlencode

import httpx
from dotenv import load_dotenv
import os

from bot.logging_config import get_logger, mask_api_key
from bot.models import OrderRequest, OrderResponse

# Load .env file
load_dotenv()


# ─── Constants ────────────────────────────────────────────────────────────────

TESTNET_BASE_URL = "https://testnet.binance.vision"
LIVE_BASE_URL = "https://api.binance.com"

MAX_RETRIES = 3
INITIAL_BACKOFF = 1.0  # seconds
REQUEST_TIMEOUT = 15.0  # seconds


class BinanceAPIError(Exception):
    """Custom exception for Binance API errors."""

    def __init__(self, code: int, message: str, response: dict = None):
        self.code = code
        self.message = message
        self.response = response or {}
        super().__init__(f"Binance API Error [{code}]: {message}")


class BinanceClient:
    """
    Wrapper around the Binance Futures REST API.

    Handles authentication, request signing, retries, and response parsing.
    All requests go through the testnet by default.

    Usage:
        client = BinanceClient()
        response = client.place_order(order_request)
    """

    def __init__(self, use_testnet: bool = True):
        """
        Initialize the Binance API client.

        Loads API credentials from environment variables and sets up
        the HTTP client with appropriate base URL.

        Args:
            use_testnet: If True, use testnet URL. If False, use live URL.

        Raises:
            ValueError: If API credentials are not found in environment.
        """
        self.logger = get_logger()

        # Load credentials
        self.api_key = os.getenv("BINANCE_API_KEY", "")
        self.api_secret = os.getenv("BINANCE_API_SECRET", "")

        if not self.api_key or not self.api_secret:
            raise ValueError(
                "API credentials not found! "
                "Set BINANCE_API_KEY and BINANCE_API_SECRET in your .env file. "
                "See .env.example for the template."
            )

        # Determine base URL
        self.use_testnet = use_testnet
        self.base_url = TESTNET_BASE_URL if use_testnet else LIVE_BASE_URL
        mode = "TESTNET" if use_testnet else "LIVE"

        self.logger.info(
            f"Initializing Binance client ({mode}) | "
            f"API Key: {mask_api_key(self.api_key)}"
        )

        # HTTP client with connection pooling
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=REQUEST_TIMEOUT,
            headers={
                "X-MBX-APIKEY": self.api_key,
            },
        )

        # Sync time with server
        self._time_offset: int = 0
        self._sync_time()

        # Exchange info cache
        self._exchange_info: Optional[dict] = None
        self._symbols_cache: dict = {}

    def close(self):
        """Close the HTTP client and release connections."""
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    # ─── Time Sync ────────────────────────────────────────────────────────

    def _sync_time(self):
        """
        Synchronize local time with Binance server time.

        Calculates the offset between local clock and server clock
        to prevent timestamp-related authentication errors.
        """
        try:
            response = self._client.get("/api/v3/time")
            server_time = response.json().get("serverTime", 0)
            local_time = int(time.time() * 1000)
            self._time_offset = server_time - local_time
            self.logger.info(
                f"Time synced with Binance server (offset: {self._time_offset}ms)"
            )
        except Exception as e:
            self.logger.warning(f"Failed to sync time: {e}. Using local time.")
            self._time_offset = 0

    # ─── Authentication ──────────────────────────────────────────────────

    def _sign_request(self, params: dict) -> dict:
        """
        Add timestamp, recvWindow, and HMAC-SHA256 signature to request parameters.

        Args:
            params: Request parameters dict.

        Returns:
            Parameters dict with timestamp and signature added.
        """
        params["timestamp"] = int(time.time() * 1000) + self._time_offset
        params["recvWindow"] = 10000
        query_string = urlencode(params)
        signature = hmac.new(
            self.api_secret.encode("utf-8"),
            query_string.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        params["signature"] = signature
        return params

    # ─── Core HTTP Method ────────────────────────────────────────────────

    def _request(
        self,
        method: str,
        endpoint: str,
        params: dict = None,
        signed: bool = True,
    ) -> dict:
        """
        Make an HTTP request to the Binance API with retry logic.

        Implements exponential backoff for transient failures:
        - HTTP 5xx server errors
        - HTTP 429 rate limit exceeded
        - Network timeouts

        Args:
            method: HTTP method (GET, POST, DELETE).
            endpoint: API endpoint path (e.g., /fapi/v1/order).
            params: Request parameters.
            signed: Whether to sign the request with HMAC.

        Returns:
            Parsed JSON response dict.

        Raises:
            BinanceAPIError: For API-level errors (invalid symbol, etc.)
            httpx.TimeoutException: After exhausting all retries.
        """
        params = params or {}
        last_exception = None

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                # Sign if required
                if signed:
                    request_params = self._sign_request(params.copy())
                else:
                    request_params = params.copy()

                self.logger.debug(
                    f"API Request: {method} {endpoint} (attempt {attempt}/{MAX_RETRIES})"
                )

                # Make the request
                if method.upper() == "GET":
                    response = self._client.get(endpoint, params=request_params)
                elif method.upper() == "POST":
                    response = self._client.post(endpoint, params=request_params)
                elif method.upper() == "DELETE":
                    response = self._client.delete(endpoint, params=request_params)
                else:
                    raise ValueError(f"Unsupported HTTP method: {method}")

                # Log rate limit info if present
                used_weight = response.headers.get("X-MBX-USED-WEIGHT-1m")
                if used_weight:
                    self.logger.debug(f"Rate limit weight used (1m): {used_weight}")

                # Handle rate limiting
                if response.status_code == 429:
                    retry_after = int(response.headers.get("Retry-After", 5))
                    self.logger.warning(
                        f"Rate limited! Waiting {retry_after}s before retry..."
                    )
                    time.sleep(retry_after)
                    continue

                # Handle server errors (retry)
                if response.status_code >= 500:
                    self.logger.warning(
                        f"Server error {response.status_code}. "
                        f"Retrying in {INITIAL_BACKOFF * (2 ** (attempt - 1))}s..."
                    )
                    time.sleep(INITIAL_BACKOFF * (2 ** (attempt - 1)))
                    continue

                # Parse response
                data = response.json()

                # Handle API errors
                if response.status_code >= 400:
                    error_code = data.get("code", response.status_code)
                    error_msg = data.get("msg", "Unknown API error")
                    self.logger.error(
                        f"API Error [{error_code}]: {error_msg} | "
                        f"Endpoint: {endpoint}"
                    )
                    raise BinanceAPIError(error_code, error_msg, data)

                self.logger.debug(f"API Response: {data}")
                return data

            except httpx.TimeoutException as e:
                last_exception = e
                backoff = INITIAL_BACKOFF * (2 ** (attempt - 1))
                self.logger.warning(
                    f"Request timeout on attempt {attempt}/{MAX_RETRIES}. "
                    f"Retrying in {backoff}s..."
                )
                time.sleep(backoff)

            except httpx.ConnectError as e:
                last_exception = e
                backoff = INITIAL_BACKOFF * (2 ** (attempt - 1))
                self.logger.warning(
                    f"Connection error on attempt {attempt}/{MAX_RETRIES}: {e}. "
                    f"Retrying in {backoff}s..."
                )
                time.sleep(backoff)

            except BinanceAPIError:
                # Don't retry API errors (client errors)
                raise

        # All retries exhausted
        self.logger.error(f"All {MAX_RETRIES} retries exhausted for {endpoint}")
        if last_exception:
            raise last_exception
        raise RuntimeError(f"Request to {endpoint} failed after {MAX_RETRIES} retries")

    # ─── Public API Methods ──────────────────────────────────────────────

    def get_exchange_info(self) -> dict:
        """
        Fetch exchange information including all trading symbols and their rules.

        Results are cached for the session duration to avoid repeated calls.

        Returns:
            Full exchangeInfo response dict.
        """
        if self._exchange_info is not None:
            return self._exchange_info

        self.logger.info("Fetching exchange info from Binance...")
        self._exchange_info = self._request("GET", "/api/v3/exchangeInfo", signed=False)

        # Build symbols cache for quick lookup
        for symbol_data in self._exchange_info.get("symbols", []):
            sym = symbol_data.get("symbol", "")
            self._symbols_cache[sym] = symbol_data

        self.logger.info(f"Loaded {len(self._symbols_cache)} trading symbols")
        return self._exchange_info

    def get_symbol_info(self, symbol: str) -> Optional[dict]:
        """
        Get trading rules for a specific symbol.

        Args:
            symbol: Trading pair (e.g., BTCUSDT).

        Returns:
            Symbol info dict or None if not found.
        """
        if not self._symbols_cache:
            self.get_exchange_info()
        return self._symbols_cache.get(symbol.upper())

    def get_ticker_price(self, symbol: str) -> dict:
        """
        Get the current price for a trading symbol.

        Args:
            symbol: Trading pair (e.g., BTCUSDT).

        Returns:
            Ticker dict with 'symbol' and 'price' keys.
        """
        return self._request(
            "GET", "/api/v3/ticker/price",
            params={"symbol": symbol.upper()},
            signed=False,
        )

    def place_order(self, order: OrderRequest) -> OrderResponse:
        """
        Place an order on Binance Spot.

        Args:
            order: OrderRequest with all order parameters.

        Returns:
            Parsed OrderResponse with execution details.

        Raises:
            BinanceAPIError: If the order is rejected by Binance.
        """
        params = order.to_api_params()
        self.logger.info(f"Placing order: {order.summary()}")
        self.logger.debug(f"Order params: {params}")

        data = self._request("POST", "/api/v3/order", params=params)
        response = OrderResponse.from_api_response(data)

        self.logger.info(
            f"Order placed successfully! "
            f"ID: {response.order_id} | Status: {response.status}"
        )
        return response

    def get_open_orders(self, symbol: str = None) -> list:
        """
        Get all open orders, optionally filtered by symbol.

        Args:
            symbol: Optional symbol filter.

        Returns:
            List of open order dicts.
        """
        params = {}
        if symbol:
            params["symbol"] = symbol.upper()
        return self._request("GET", "/api/v3/openOrders", params=params)

    def get_all_orders(self, symbol: str, limit: int = 50) -> list:
        """
        Get order history for a specific symbol.

        Args:
            symbol: Trading pair (required by Binance).
            limit: Maximum number of orders to return (default: 50).

        Returns:
            List of order dicts sorted by time.
        """
        params = {"symbol": symbol.upper(), "limit": limit}
        return self._request("GET", "/api/v3/allOrders", params=params)

    def get_account_info(self) -> dict:
        """
        Get account information including balances.

        Returns:
            Account info dict.
        """
        return self._request("GET", "/api/v3/account")

    def get_balance(self) -> list:
        """
        Get account balance for all assets.

        Returns:
            List of balance dicts.
        """
        res = self.get_account_info()
        balances = res.get("balances", [])
        
        formatted_balances = []
        for b in balances:
            free = float(b.get("free", 0))
            locked = float(b.get("locked", 0))
            total = free + locked
            if total > 0:
                formatted_balances.append({
                    "asset": b.get("asset", ""),
                    "balance": str(total),
                    "available": str(free),
                    "unrealized_pnl": "0.0"
                })
        return formatted_balances
