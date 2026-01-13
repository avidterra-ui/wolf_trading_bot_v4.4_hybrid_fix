"""
Symbol utilities for Wolf Trading Bot v10.0.
Handles symbol extraction and normalization for BingX format.

CRITICAL v4.4/v10.0:
- Supports numeric symbols like 4-USDT, 1INCH-USDT, 1000PEPE-USDT
- Normalizes various formats to BingX standard: BASE-USDT
- Extracts symbols from Telegram signal formats
"""

import re
from typing import Optional, Set

from .logging_setup import get_logger

logger = get_logger(__name__)


# Valid BingX symbols cache (populated from contracts endpoint)
VALID_SYMBOLS: Set[str] = set()


def set_valid_symbols(symbols: Set[str]):
    """Set the valid symbols cache."""
    global VALID_SYMBOLS
    VALID_SYMBOLS = symbols
    logger.info(f"Loaded {len(VALID_SYMBOLS)} valid symbols")


def is_valid_symbol(symbol: str) -> bool:
    """
    Check if a symbol is valid for trading.
    
    If VALID_SYMBOLS is empty (not loaded), returns True to allow trading.
    """
    if not VALID_SYMBOLS:
        # Not loaded yet - allow
        return True
    return symbol in VALID_SYMBOLS


def normalize_symbol(symbol: str) -> str:
    """
    Normalize symbol to BingX USDT-M format: BASE-USDT.
    
    Handles various input formats:
    - BTCUSDT -> BTC-USDT
    - BTC/USDT -> BTC-USDT
    - BTC-USDT -> BTC-USDT (no change)
    - 4USDT -> 4-USDT
    - 1000PEPEUSDT -> 1000PEPE-USDT
    - 4(USDT) -> 4-USDT
    
    Args:
        symbol: Raw symbol string
        
    Returns:
        Normalized symbol in BASE-USDT format
    """
    if not symbol:
        return ""
    
    # Uppercase and strip
    symbol = symbol.upper().strip()
    
    # Remove parentheses
    symbol = symbol.replace('(', '').replace(')', '')
    
    # Remove spaces
    symbol = symbol.replace(' ', '')
    
    # Remove hash prefix
    if symbol.startswith('#'):
        symbol = symbol[1:]
    
    # Remove dollar prefix
    if symbol.startswith('$'):
        symbol = symbol[1:]
    
    # Check if already has dash before USDT
    if '-USDT' in symbol:
        return symbol
    
    # Replace / with dash
    if '/USDT' in symbol:
        return symbol.replace('/USDT', '-USDT')
    
    # Add dash before USDT if not present
    if symbol.endswith('USDT'):
        base = symbol[:-4]  # Remove 'USDT'
        return f"{base}-USDT"
    
    # If no USDT suffix, add it
    if not symbol.endswith('USDT') and not symbol.endswith('-USDT'):
        return f"{symbol}-USDT"
    
    return symbol


def extract_symbol_from_various_formats(text: str) -> Optional[str]:
    """
    Extract trading symbol from various Telegram signal formats.
    
    Supported formats:
    - COIN NAME: BTC(USDT)
    - COIN NAME: 4(USDT)  <- Numeric symbols
    - COIN NAME: 1000LUNC(USDT)
    - #BTC/USDT
    - #4/USDT
    - BTCUSDT
    - BTC-USDT
    - $BTC
    
    Args:
        text: Message text to parse
        
    Returns:
        Normalized symbol (e.g., BTC-USDT) or None if not found
    """
    if not text:
        return None
    
    # Normalize text
    text_upper = text.upper()
    
    # Pattern 1: "COIN NAME: BASE(USDT)" or "COIN NAME: BASE (USDT)"
    # This handles both letter-based and numeric symbols
    coin_name_pattern = r"COIN\s*NAME\s*[:\-]?\s*([A-Z0-9#_]+)\s*\(?(?:USDT)?\)?"
    match = re.search(coin_name_pattern, text_upper, re.IGNORECASE)
    if match:
        base = match.group(1).strip()
        # Clean up base
        base = base.replace('#', '').replace('$', '')
        symbol = normalize_symbol(f"{base}USDT")
        logger.debug(f"Extracted symbol from COIN NAME: {symbol}")
        return symbol
    
    # Pattern 2: "#BASE/USDT" or "#BASEUSDT"
    hash_pattern = r"#([A-Z0-9]+)\s*[/\-]?\s*USDT"
    match = re.search(hash_pattern, text_upper)
    if match:
        base = match.group(1)
        symbol = normalize_symbol(f"{base}USDT")
        logger.debug(f"Extracted symbol from hashtag: {symbol}")
        return symbol
    
    # Pattern 3: Standalone "BASEUSDT" or "BASE-USDT"
    standalone_pattern = r"\b([A-Z0-9]+)\s*[-/]?\s*USDT\b"
    matches = re.findall(standalone_pattern, text_upper)
    for base in matches:
        # Skip if too short (likely noise) or if it's a number that looks like a price
        if len(base) >= 1 and not re.match(r'^\d+\.\d+$', base):
            symbol = normalize_symbol(f"{base}USDT")
            logger.debug(f"Extracted standalone symbol: {symbol}")
            return symbol
    
    # Pattern 4: "$BASE" style
    dollar_pattern = r"\$([A-Z0-9]+)\b"
    match = re.search(dollar_pattern, text_upper)
    if match:
        base = match.group(1)
        symbol = normalize_symbol(f"{base}USDT")
        logger.debug(f"Extracted dollar symbol: {symbol}")
        return symbol
    
    # No symbol found
    logger.debug("No symbol found in text")
    return None


def extract_base_from_symbol(symbol: str) -> str:
    """
    Extract base currency from symbol.
    
    Examples:
        BTC-USDT -> BTC
        ETH-USDT -> ETH
        4-USDT -> 4
    """
    if not symbol:
        return ""
    
    symbol = symbol.upper()
    
    # Remove -USDT suffix
    if '-USDT' in symbol:
        return symbol.replace('-USDT', '')
    
    # Remove USDT suffix
    if symbol.endswith('USDT'):
        return symbol[:-4]
    
    return symbol


def is_numeric_symbol(symbol: str) -> bool:
    """
    Check if symbol has a purely numeric base.
    
    Examples:
        4-USDT -> True
        BTC-USDT -> False
        1INCH-USDT -> False (has letters)
    """
    base = extract_base_from_symbol(symbol)
    return base.isdigit()


def validate_symbol_format(symbol: str) -> bool:
    """
    Validate that symbol is in correct BingX format.
    
    Valid format: BASE-USDT where BASE is alphanumeric
    """
    if not symbol:
        return False
    
    # Must end with -USDT
    if not symbol.endswith('-USDT'):
        return False
    
    # Base must be alphanumeric
    base = symbol[:-5]  # Remove -USDT
    if not base:
        return False
    
    return bool(re.match(r'^[A-Z0-9]+$', base))
