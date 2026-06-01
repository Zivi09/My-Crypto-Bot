"""
Data models for the trading bot.

Defines enums for order sides/types/statuses and dataclasses
for order requests and responses.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional
from datetime import datetime


class OrderSide(str, Enum):
    """Order side: BUY (long) or SELL (short)."""
    BUY = "BUY"
    SELL = "SELL"

    def __str__(self):
        return self.value


class OrderType(str, Enum):
    """Order type: MARKET (immediate) or LIMIT (at specific price)."""
    MARKET = "MARKET"
    LIMIT = "LIMIT"

    def __str__(self):
        return self.value


class OrderStatus(str, Enum):
    """Binance order status values."""
    NEW = "NEW"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELED = "CANCELED"
    EXPIRED = "EXPIRED"
    REJECTED = "REJECTED"
    NEW_INSURANCE = "NEW_INSURANCE"
    NEW_ADL = "NEW_ADL"

    def __str__(self):
        return self.value


@dataclass
class OrderRequest:
    """
    Represents a user's order request before submission to Binance.

    Attributes:
        symbol: Trading pair (e.g., BTCUSDT)
        side: BUY or SELL
        order_type: MARKET or LIMIT
        quantity: Order size in base asset
        price: Price level (required for LIMIT orders only)
        time_in_force: Time in force for LIMIT orders (default: GTC)
    """
    symbol: str
    side: OrderSide
    order_type: OrderType
    quantity: float
    price: Optional[float] = None
    time_in_force: str = "GTC"

    def to_api_params(self) -> dict:
        """Convert to Binance API request parameters."""
        params = {
            "symbol": self.symbol.upper(),
            "side": str(self.side),
            "type": str(self.order_type),
            "quantity": str(self.quantity),
        }
        if self.order_type == OrderType.LIMIT:
            if self.price is not None:
                params["price"] = str(self.price)
            params["timeInForce"] = self.time_in_force
        return params

    def summary(self) -> str:
        """Human-readable summary of the order request."""
        parts = [
            f"Symbol: {self.symbol.upper()}",
            f"Side: {self.side}",
            f"Type: {self.order_type}",
            f"Quantity: {self.quantity}",
        ]
        if self.order_type == OrderType.LIMIT and self.price is not None:
            parts.append(f"Price: ${self.price:,.2f}")
        return " | ".join(parts)


@dataclass
class OrderResponse:
    """
    Parsed response from Binance after order placement.

    Attributes:
        order_id: Binance order ID
        symbol: Trading pair
        status: Order status (NEW, FILLED, etc.)
        side: BUY or SELL
        order_type: MARKET or LIMIT
        orig_qty: Original requested quantity
        executed_qty: Actually executed quantity
        avg_price: Average fill price
        commission: Total commission charged
        time_in_force: Time in force
        client_order_id: Client-assigned order ID
        update_time: Last update timestamp
        raw_response: Full API response dict
    """
    order_id: int
    symbol: str
    status: str
    side: str
    order_type: str
    orig_qty: float
    executed_qty: float
    avg_price: float
    commission: float
    time_in_force: str = ""
    client_order_id: str = ""
    update_time: Optional[datetime] = None
    raw_response: dict = field(default_factory=dict)

    @classmethod
    def from_api_response(cls, data: dict) -> "OrderResponse":
        """
        Parse a Binance API order response into an OrderResponse object.

        Args:
            data: Raw JSON response dict from Binance API.

        Returns:
            Parsed OrderResponse instance.
        """
        # Parse update time if available (transactTime is used on Spot)
        update_time = None
        timestamp = data.get("updateTime") or data.get("transactTime")
        if timestamp:
            try:
                update_time = datetime.fromtimestamp(timestamp / 1000)
            except (ValueError, OSError):
                pass

        # Calculate average fill price (Spot does not return avgPrice directly)
        executed_qty = float(data.get("executedQty", 0))
        cummulative_quote_qty = float(data.get("cummulativeQuoteQty", 0))
        
        avg_price = 0.0
        if "avgPrice" in data:
            avg_price = float(data["avgPrice"])
        elif executed_qty > 0 and cummulative_quote_qty > 0:
            avg_price = cummulative_quote_qty / executed_qty
        else:
            avg_price = float(data.get("price", 0) or 0)

        # Sum up commissions if fills list is present (Spot API standard)
        commission = 0.0
        if "fills" in data and data["fills"]:
            commission = sum(float(fill.get("commission", 0)) for fill in data["fills"])
        else:
            commission = float(data.get("cumCommission", 0) or data.get("commission", 0))

        return cls(
            order_id=data.get("orderId", 0),
            symbol=data.get("symbol", ""),
            status=data.get("status", "UNKNOWN"),
            side=data.get("side", ""),
            order_type=data.get("type", ""),
            orig_qty=float(data.get("origQty", 0)),
            executed_qty=executed_qty,
            avg_price=avg_price,
            commission=commission,
            time_in_force=data.get("timeInForce", ""),
            client_order_id=data.get("clientOrderId", ""),
            update_time=update_time,
            raw_response=data,
        )


@dataclass
class SymbolInfo:
    """
    Extracted symbol trading rules from Binance exchangeInfo.

    Attributes:
        symbol: Trading pair name
        base_asset: Base asset (e.g., BTC)
        quote_asset: Quote asset (e.g., USDT)
        price_precision: Decimal precision for prices
        quantity_precision: Decimal precision for quantities
        min_qty: Minimum order quantity
        max_qty: Maximum order quantity
        step_size: Quantity step size
        min_price: Minimum price
        max_price: Maximum price
        tick_size: Price tick size
        min_notional: Minimum notional value
    """
    symbol: str
    base_asset: str = ""
    quote_asset: str = ""
    price_precision: int = 8
    quantity_precision: int = 8
    min_qty: float = 0.0
    max_qty: float = 0.0
    step_size: float = 0.0
    min_price: float = 0.0
    max_price: float = 0.0
    tick_size: float = 0.0
    min_notional: float = 0.0

    @classmethod
    def from_exchange_info(cls, symbol_data: dict) -> "SymbolInfo":
        """
        Parse symbol info from Binance exchangeInfo response.

        Args:
            symbol_data: Single symbol entry from exchangeInfo['symbols'].

        Returns:
            Parsed SymbolInfo instance.
        """
        info = cls(
            symbol=symbol_data.get("symbol", ""),
            base_asset=symbol_data.get("baseAsset", ""),
            quote_asset=symbol_data.get("quoteAsset", ""),
            price_precision=symbol_data.get("pricePrecision", 8),
            quantity_precision=symbol_data.get("quantityPrecision", 8),
        )

        # Extract filter values
        for f in symbol_data.get("filters", []):
            filter_type = f.get("filterType", "")

            if filter_type == "LOT_SIZE":
                info.min_qty = float(f.get("minQty", 0))
                info.max_qty = float(f.get("maxQty", 0))
                info.step_size = float(f.get("stepSize", 0))

            elif filter_type == "PRICE_FILTER":
                info.min_price = float(f.get("minPrice", 0))
                info.max_price = float(f.get("maxPrice", 0))
                info.tick_size = float(f.get("tickSize", 0))

            elif filter_type in ("MIN_NOTIONAL", "NOTIONAL"):
                info.min_notional = float(
                    f.get("notional", 0)
                    or f.get("minNotional", 0)
                    or f.get("min_notional", 0)
                    or 0
                )

        return info
