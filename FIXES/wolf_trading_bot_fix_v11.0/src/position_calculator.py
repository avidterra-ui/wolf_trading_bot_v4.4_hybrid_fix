"""
Position size calculator for Wolf Trading Bot v9.0.
Correct futures contract calculation for BingX USDT-M perpetuals.

CRITICAL v9.0 FIX:
- Correct position sizing: quantity = (margin * leverage) / entry_price
- Respects contract precision, min/max quantity, and tick size
- Aligns with BingX USDT-M perpetual rules

Example:
    margin = 1 USDT
    leverage = 50x
    entry_price = 0.5
    => exposure = 50 USDT
    => quantity = 100 contracts
"""

from decimal import Decimal, ROUND_DOWN, ROUND_UP, InvalidOperation
from dataclasses import dataclass
from typing import Optional, Dict, Any
import math

from .utils.logging_setup import get_logger

logger = get_logger(__name__)


@dataclass
class ContractSpec:
    """
    Contract specifications from BingX API.
    
    Fields from /openApi/swap/v2/quote/contracts:
    - quantityPrecision: Decimal places for quantity
    - pricePrecision: Decimal places for price
    - minQty: Minimum quantity
    - maxQty: Maximum quantity (if any)
    - tickSize: Price tick size
    """
    symbol: str
    quantity_precision: int = 4
    price_precision: int = 4
    min_qty: float = 0.001
    max_qty: Optional[float] = None
    tick_size: float = 0.0001
    
    @classmethod
    def from_contract_info(cls, symbol: str, contract_info: Dict[str, Any]) -> "ContractSpec":
        """Create ContractSpec from BingX contract info response."""
        return cls(
            symbol=symbol,
            quantity_precision=int(contract_info.get("quantityPrecision", 4)),
            price_precision=int(contract_info.get("pricePrecision", 4)),
            min_qty=float(contract_info.get("minQty", 0.001)),
            max_qty=float(contract_info.get("maxQty")) if contract_info.get("maxQty") else None,
            tick_size=float(contract_info.get("tickSize", 0.0001)),
        )


@dataclass
class PositionCalculation:
    """
    Result of position size calculation.
    
    v9.0: Includes all relevant values for display and validation.
    """
    margin_usdt: float           # Input margin
    leverage: int                # Input leverage
    entry_price: float           # Entry price used
    exposure_usdt: float         # margin * leverage
    raw_quantity: float          # exposure / price (before rounding)
    quantity: float              # Final quantity (after rounding/capping)
    quantity_precision: int      # Precision used
    is_capped_min: bool          # Was capped at minimum
    is_capped_max: bool          # Was capped at maximum
    warning: Optional[str] = None  # Warning message if any


def calculate_exposure(margin_usdt: float, leverage: int) -> float:
    """
    Calculate total exposure.
    
    Formula: exposure = margin * leverage
    
    Args:
        margin_usdt: Margin amount in USDT
        leverage: Leverage multiplier
        
    Returns:
        Total exposure in USDT
        
    Example:
        margin = 1 USDT, leverage = 50x
        => exposure = 50 USDT
    """
    return margin_usdt * leverage


def calculate_quantity_raw(exposure_usdt: float, entry_price: float) -> float:
    """
    Calculate raw quantity (before precision rounding).
    
    Formula: quantity = exposure / entry_price
    
    Args:
        exposure_usdt: Total exposure in USDT
        entry_price: Entry price
        
    Returns:
        Raw quantity (may have excess precision)
        
    Example:
        exposure = 50 USDT, price = 0.5
        => quantity = 100
    """
    if entry_price <= 0:
        raise ValueError(f"Entry price must be positive, got {entry_price}")
    return exposure_usdt / entry_price


def round_quantity_precise(
    quantity: float,
    precision: int,
    round_mode: str = "down"
) -> float:
    """
    Round quantity to contract precision using Decimal for accuracy.
    
    CRITICAL v9.0: Uses Decimal to avoid floating-point precision issues.
    
    Args:
        quantity: Raw quantity to round
        precision: Number of decimal places
        round_mode: "down" (conservative) or "up"
        
    Returns:
        Rounded quantity
    """
    try:
        q_decimal = Decimal(str(quantity))
        
        # Create quantize string (e.g., "0.0001" for precision=4)
        if precision > 0:
            quantize_str = "0." + "0" * precision
        else:
            quantize_str = "1"
        
        rounding = ROUND_DOWN if round_mode == "down" else ROUND_UP
        rounded = q_decimal.quantize(Decimal(quantize_str), rounding=rounding)
        
        return float(rounded)
        
    except (InvalidOperation, ValueError) as e:
        logger.warning(f"Decimal rounding failed: {e}, falling back to standard round")
        factor = 10 ** precision
        if round_mode == "down":
            return math.floor(quantity * factor) / factor
        else:
            return math.ceil(quantity * factor) / factor


def calculate_position_size(
    margin_usdt: float,
    leverage: int,
    entry_price: float,
    contract_spec: Optional[ContractSpec] = None,
) -> PositionCalculation:
    """
    Calculate position size for BingX USDT-M perpetual futures.
    
    CRITICAL v9.0 FIX:
    - Formula: quantity = (margin * leverage) / entry_price
    - Respects contract precision, min/max quantity
    - Uses Decimal for precision
    
    Args:
        margin_usdt: Position margin in USDT
        leverage: Leverage multiplier
        entry_price: Entry price
        contract_spec: Optional contract specifications
        
    Returns:
        PositionCalculation with all relevant values
        
    Example:
        margin = 1 USDT, leverage = 50x, price = 0.5
        => exposure = 50 USDT
        => quantity = 100 contracts
    """
    # Use default spec if not provided
    if contract_spec is None:
        contract_spec = ContractSpec(symbol="DEFAULT")
    
    # Calculate exposure and raw quantity
    exposure_usdt = calculate_exposure(margin_usdt, leverage)
    raw_quantity = calculate_quantity_raw(exposure_usdt, entry_price)
    
    logger.debug(
        f"[POSITION_CALC] margin={margin_usdt} USDT, leverage={leverage}x, "
        f"price={entry_price} => exposure={exposure_usdt} USDT, raw_qty={raw_quantity}"
    )
    
    # Round to contract precision
    quantity = round_quantity_precise(
        raw_quantity,
        contract_spec.quantity_precision,
        round_mode="down"  # Conservative - never exceed target position
    )
    
    is_capped_min = False
    is_capped_max = False
    warning = None
    
    # Apply minimum quantity constraint
    if quantity < contract_spec.min_qty:
        logger.warning(
            f"[POSITION_CALC] Quantity {quantity} below minimum {contract_spec.min_qty}, "
            f"setting to minimum"
        )
        quantity = contract_spec.min_qty
        is_capped_min = True
        warning = f"Quantity capped at minimum ({contract_spec.min_qty})"
    
    # Apply maximum quantity constraint (if defined)
    if contract_spec.max_qty and quantity > contract_spec.max_qty:
        logger.warning(
            f"[POSITION_CALC] Quantity {quantity} above maximum {contract_spec.max_qty}, "
            f"capping to maximum"
        )
        quantity = contract_spec.max_qty
        is_capped_max = True
        warning = f"Quantity capped at maximum ({contract_spec.max_qty})"
    
    logger.info(
        f"[POSITION_CALC] Final: {quantity} contracts "
        f"(margin={margin_usdt}, leverage={leverage}x, exposure={exposure_usdt} USDT)"
    )
    
    return PositionCalculation(
        margin_usdt=margin_usdt,
        leverage=leverage,
        entry_price=entry_price,
        exposure_usdt=exposure_usdt,
        raw_quantity=raw_quantity,
        quantity=quantity,
        quantity_precision=contract_spec.quantity_precision,
        is_capped_min=is_capped_min,
        is_capped_max=is_capped_max,
        warning=warning,
    )


def calculate_quantity_from_contract_info(
    margin_usdt: float,
    leverage: int,
    entry_price: float,
    contract_info: Optional[Dict[str, Any]] = None,
) -> float:
    """
    Simplified function to calculate quantity from contract info dictionary.
    
    This is the function that should replace the existing calculate_quantity
    in bingx_client.py.
    
    Args:
        margin_usdt: Position margin in USDT
        leverage: Leverage multiplier
        entry_price: Entry price
        contract_info: BingX contract info dictionary
        
    Returns:
        Final quantity adjusted for contract specifications
    """
    if contract_info:
        spec = ContractSpec.from_contract_info(
            symbol=contract_info.get("symbol", "UNKNOWN"),
            contract_info=contract_info
        )
    else:
        spec = None
    
    result = calculate_position_size(
        margin_usdt=margin_usdt,
        leverage=leverage,
        entry_price=entry_price,
        contract_spec=spec,
    )
    
    return result.quantity


# Alias for backward compatibility
def calculate_quantity(
    position_usdt: float,
    price: float,
    contract_info: Optional[Dict[str, Any]] = None,
    leverage: int = 1,
) -> float:
    """
    DEPRECATED: Use calculate_quantity_from_contract_info instead.
    
    This function maintains the old signature for backward compatibility
    but now uses the correct formula: (margin * leverage) / price
    
    Note: The old formula was: position_usdt / price
    The new formula is: (position_usdt * leverage) / price
    
    If leverage is not provided (defaults to 1), behavior matches old function.
    """
    logger.warning(
        "[DEPRECATED] calculate_quantity() is deprecated. "
        "Use calculate_quantity_from_contract_info() instead."
    )
    
    return calculate_quantity_from_contract_info(
        margin_usdt=position_usdt,
        leverage=leverage,
        entry_price=price,
        contract_info=contract_info,
    )
