"""
Input validation for trading bot orders.

Validates all user inputs before they reach the Binance API:
  - Symbol format and existence
  - Order side (BUY/SELL)
  - Order type (MARKET/LIMIT)
  - Quantity (positive, respects LOT_SIZE)
  - Price (positive for LIMIT, not allowed for MARKET)

Each validator returns (is_valid: bool, message: str).
"""

import math
from typing import Tuple, List, Optional

from bot.models import OrderRequest, OrderSide, OrderType, SymbolInfo


def validate_symbol(symbol: str, exchange_info: dict) -> Tuple[bool, str]:
    """
    Validate that a symbol exists on Binance.

    Args:
        symbol: Trading pair to validate (e.g., BTCUSDT).
        exchange_info: Full exchangeInfo response from Binance.

    Returns:
        Tuple of (is_valid, message).
    """
    if not symbol or not symbol.strip():
        return False, "Symbol cannot be empty"

    symbol = symbol.upper().strip()

    # Check if the symbol exists in exchange info
    valid_symbols = {s["symbol"] for s in exchange_info.get("symbols", [])}

    if symbol not in valid_symbols:
        # Suggest similar symbols
        suggestions = [s for s in valid_symbols if symbol[:3] in s][:5]
        hint = ""
        if suggestions:
            hint = f"\n   💡 Did you mean: {', '.join(sorted(suggestions)[:5])}?"
        return False, f"Symbol '{symbol}' not found on Binance.{hint}"

    return True, f"Symbol found: {symbol}"


def validate_side(side: str) -> Tuple[bool, str]:
    """
    Validate order side.

    Args:
        side: Order side string (should be BUY or SELL).

    Returns:
        Tuple of (is_valid, message).
    """
    if not side:
        return False, "Side cannot be empty"

    side = side.upper().strip()
    valid_sides = {s.value for s in OrderSide}

    if side not in valid_sides:
        return False, f"Invalid side '{side}'. Must be BUY or SELL"

    return True, f"Side: {side}"


def validate_order_type(order_type: str) -> Tuple[bool, str]:
    """
    Validate order type.

    Args:
        order_type: Order type string (should be MARKET or LIMIT).

    Returns:
        Tuple of (is_valid, message).
    """
    if not order_type:
        return False, "Order type cannot be empty"

    order_type = order_type.upper().strip()
    valid_types = {t.value for t in OrderType}

    if order_type not in valid_types:
        return False, f"Invalid order type '{order_type}'. Must be MARKET or LIMIT"

    return True, f"Order type: {order_type}"


def validate_quantity(
    quantity: float, symbol_info: Optional[SymbolInfo] = None
) -> Tuple[bool, str]:
    """
    Validate order quantity against Binance LOT_SIZE rules.

    Checks:
      - Quantity is positive
      - Quantity >= minQty
      - Quantity <= maxQty
      - Quantity is a multiple of stepSize

    Args:
        quantity: Order quantity.
        symbol_info: Optional SymbolInfo for detailed validation.

    Returns:
        Tuple of (is_valid, message).
    """
    if quantity <= 0:
        return False, "Quantity must be a positive number"

    if symbol_info is None:
        return True, "Quantity validated (no symbol rules available)"

    # Check minimum quantity
    if symbol_info.min_qty > 0 and quantity < symbol_info.min_qty:
        return False, (
            f"Quantity {quantity} is below minimum {symbol_info.min_qty} "
            f"for {symbol_info.symbol}"
        )

    # Check maximum quantity
    if symbol_info.max_qty > 0 and quantity > symbol_info.max_qty:
        return False, (
            f"Quantity {quantity} exceeds maximum {symbol_info.max_qty} "
            f"for {symbol_info.symbol}"
        )

    # Check step size (lot size)
    if symbol_info.step_size > 0:
        # Calculate how many steps the quantity represents
        remainder = (quantity - symbol_info.min_qty) % symbol_info.step_size
        if remainder > 1e-10 and abs(remainder - symbol_info.step_size) > 1e-10:
            return False, (
                f"Quantity {quantity} doesn't match step size {symbol_info.step_size}. "
                f"Try: {_round_step_size(quantity, symbol_info.step_size)}"
            )

    return True, "Quantity validated"


def validate_price(
    price: Optional[float],
    order_type: str,
    symbol_info: Optional[SymbolInfo] = None,
) -> Tuple[bool, str]:
    """
    Validate order price based on order type and Binance PRICE_FILTER rules.

    - MARKET orders: price should not be specified
    - LIMIT orders: price is required, must be positive, must respect tick size

    Args:
        price: Order price (None for MARKET).
        order_type: MARKET or LIMIT.
        symbol_info: Optional SymbolInfo for tick size validation.

    Returns:
        Tuple of (is_valid, message).
    """
    order_type = order_type.upper()

    if order_type == "MARKET":
        if price is not None:
            return False, "Price should not be specified for MARKET orders"
        return True, "Market order — price determined by market"

    # LIMIT order — price is required
    if price is None:
        return False, "Price is required for LIMIT orders"

    if price <= 0:
        return False, "Price must be a positive number (e.g., 45000.50)"

    if symbol_info is None:
        return True, f"Price validated: ${price:,.2f}"

    # Check min/max price
    if symbol_info.min_price > 0 and price < symbol_info.min_price:
        return False, (
            f"Price ${price:,.2f} is below minimum ${symbol_info.min_price:,.2f}"
        )

    if symbol_info.max_price > 0 and price > symbol_info.max_price:
        return False, (
            f"Price ${price:,.2f} exceeds maximum ${symbol_info.max_price:,.2f}"
        )

    # Check tick size
    if symbol_info.tick_size > 0:
        remainder = price % symbol_info.tick_size
        if remainder > 1e-10 and abs(remainder - symbol_info.tick_size) > 1e-10:
            corrected = _round_tick_size(price, symbol_info.tick_size)
            return False, (
                f"Price ${price} doesn't match tick size {symbol_info.tick_size}. "
                f"Try: ${corrected:,.2f}"
            )

    return True, f"Price validated: ${price:,.2f}"


def validate_order(
    order: OrderRequest, exchange_info: dict
) -> List[str]:
    """
    Run all validators on an order request.

    Args:
        order: The OrderRequest to validate.
        exchange_info: Full exchangeInfo response from Binance.

    Returns:
        List of error messages. Empty list means validation passed.
    """
    errors = []

    # Validate symbol
    valid, msg = validate_symbol(order.symbol, exchange_info)
    if not valid:
        errors.append(msg)
        return errors  # Can't validate further without valid symbol

    # Get symbol info for detailed validation
    symbol_info = None
    for s in exchange_info.get("symbols", []):
        if s["symbol"] == order.symbol.upper():
            symbol_info = SymbolInfo.from_exchange_info(s)
            break

    # Validate side
    valid, msg = validate_side(str(order.side))
    if not valid:
        errors.append(msg)

    # Validate order type
    valid, msg = validate_order_type(str(order.order_type))
    if not valid:
        errors.append(msg)

    # Validate quantity
    valid, msg = validate_quantity(order.quantity, symbol_info)
    if not valid:
        errors.append(msg)

    # Validate price
    valid, msg = validate_price(order.price, str(order.order_type), symbol_info)
    if not valid:
        errors.append(msg)

    return errors


# ─── Helper Functions ────────────────────────────────────────────────────────


def _round_step_size(quantity: float, step_size: float) -> float:
    """Round quantity down to the nearest step size."""
    if step_size <= 0:
        return quantity
    precision = int(round(-math.log10(step_size)))
    return math.floor(quantity * (10 ** precision)) / (10 ** precision)


def _round_tick_size(price: float, tick_size: float) -> float:
    """Round price to the nearest tick size."""
    if tick_size <= 0:
        return price
    precision = int(round(-math.log10(tick_size)))
    return round(round(price / tick_size) * tick_size, precision)


def parse_float(value: str) -> Tuple[bool, float, str]:
    """
    Safely parse a string to float with user-friendly error messages.

    Args:
        value: String to parse.

    Returns:
        Tuple of (success, parsed_value, error_message).
    """
    if not value or not value.strip():
        return False, 0.0, "Value cannot be empty"

    try:
        result = float(value.strip())
        return True, result, ""
    except ValueError:
        return False, 0.0, f"'{value}' is not a valid number (e.g., 0.1 or 45000.50)"
