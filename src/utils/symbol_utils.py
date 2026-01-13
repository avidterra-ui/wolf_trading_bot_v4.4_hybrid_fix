"""
Symbol normalization utilities for Wolf Trading Bot v4.4.
Ensures consistent BingX USDT-M Swap V2 symbol format across all parsers.

CRITICAL BingX USDT-M Swap V2 Requirements:
- Symbols MUST use a dash separator
- Format: BASE-USDT  
- Use the EXACT `symbol` field returned by the API

VALID:  BTC-USDT, ETH-USDT, TRADOOR-USDT, 4-USDT, 1INCH-USDT, 1000PEPE-USDT
INVALID: BTCUSDT, BTC/USDT

CRITICAL v4.4 - NUMERIC SYMBOLS (Mandatory Bug Fix):
Symbols like 4-USDT, 1000PEPE-USDT, 1INCH-USDT ARE VALID.
The parser MUST:
- Accept letters + numbers
- Parse signals like COIN NAME: 4(USDT)
- Accept formats: 4(USDT), 4USDT, 4-USDT, BTCUSDT
- Normalize signal text: uppercase; replace parentheses with nothing; remove spaces
- Extract symbol via boundary-delimited pattern capturing uppercase letters and digits ending with USDT
- Normalize to BingX format: BTCUSDT -> BTC-USDT; 4USDT -> 4-USDT
"""

import re
from typing import Optional

try:
    from .logging_setup import get_logger
except ImportError:
    # Fallback for direct execution
    import logging
    def get_logger(name):
        return logging.getLogger(name)

logger = get_logger(__name__)


# ════════════════════════════════════════════════════════════════════════════════
# CRITICAL v4.4: Regex patterns for numeric symbol extraction
# ════════════════════════════════════════════════════════════════════════════════
# Per prompt Part 1 - Numeric symbol bug fix (mandatory):
# - Parse signals like COIN NAME: 4(USDT)
# - Accept formats: 4(USDT), 4USDT, 4-USDT, BTCUSDT
# - Normalize signal text: uppercase; replace parentheses with nothing; remove spaces
# - Extract symbol via boundary-delimited pattern
# ════════════════════════════════════════════════════════════════════════════════

# Primary pattern: Matches any alphanumeric token ending with USDT (with or without dash)
NUMERIC_SYMBOL_PATTERN = re.compile(r'\b([A-Z0-9]+-?USDT)\b', re.IGNORECASE)

# Pattern for extracting base token before USDT (handles: 4USDT, BTCUSDT, 1INCHUSDT)
BASE_TOKEN_PATTERN = re.compile(r'\b([A-Z0-9]+)(?:-?USDT)\b', re.IGNORECASE)


def normalize_signal_text(text: str) -> str:
    """
    Normalize signal text per prompt Part 1:
    - Uppercase
    - Replace parentheses with nothing
    - Remove spaces
    
    Args:
        text: Raw signal text
        
    Returns:
        Normalized text
    """
    # Step 1: Uppercase
    normalized = text.upper()
    
    # Step 2: Replace parentheses with nothing
    normalized = normalized.replace('(', '').replace(')', '')
    
    # Step 3: Remove extra spaces (but keep some structure for parsing)
    normalized = re.sub(r'\s+', ' ', normalized).strip()
    
    return normalized


def normalize_symbol(raw_symbol: str) -> str:
    """
    Normalize symbol to BingX USDT-M Swap V2 format: BASE-USDT (with dash).
    
    CRITICAL v4.4 (Prompt Part 1 - Numeric Symbol Bug Fix):
    - Parse signals like COIN NAME: 4(USDT)
    - Accept formats: 4(USDT), 4USDT, 4-USDT, BTCUSDT
    - Normalize to BingX format: BTCUSDT -> BTC-USDT; 4USDT -> 4-USDT
    
    Examples:
        "THE(USDT)" -> "THE-USDT"
        "#BEAT/USDT" -> "BEAT-USDT"
        "1000LUNC (USDT)" -> "1000LUNC-USDT"
        "ICNTUSDT" -> "ICNT-USDT"
        "$ICNT" -> "ICNT-USDT"
        "#TRADOOR/USDT" -> "TRADOOR-USDT"
        "BTC-USDT" -> "BTC-USDT" (already correct)
        "4USDT" -> "4-USDT" (numeric symbol)
        "4(USDT)" -> "4-USDT" (numeric with parentheses)
        "4-USDT" -> "4-USDT" (numeric already correct)
        "1INCHUSDT" -> "1INCH-USDT"
        "1000PEPE-USDT" -> "1000PEPE-USDT"
    
    Args:
        raw_symbol: Raw symbol string from any source (text, OCR, etc.)
        
    Returns:
        Normalized symbol in BASE-USDT format, or empty string if invalid
    """
    if not raw_symbol:
        logger.debug("Empty symbol provided")
        return ''
    
    # Common symbol typo corrections
    typo_corrections = {
        'STROJ': 'STORJ',  # Common typo: O instead of R
        # Add more corrections as needed
    }
    
    # Step 1: Normalize input text per prompt Part 1
    # - Uppercase
    # - Replace parentheses with nothing  
    # - Remove spaces
    cleaned = raw_symbol.upper()
    cleaned = cleaned.replace('(', '').replace(')', '')
    cleaned = cleaned.replace(' ', '')
    
    # Step 2: Remove special characters but keep dashes temporarily
    cleaned = re.sub(r'[$#/]', '', cleaned)
    
    # Step 3: Remove any existing dash for normalization
    cleaned = cleaned.replace('-', '')
    
    # Step 4: Remove duplicate USDT and trailing USDT to get base token
    cleaned = re.sub(r'(USDT)+$', '', cleaned)
    
    # Step 5: Apply typo corrections
    if cleaned in typo_corrections:
        corrected = typo_corrections[cleaned]
        logger.debug(f"Applied typo correction: '{cleaned}' -> '{corrected}'")
        cleaned = corrected
    
    # Step 6: Construct final format: BASE-USDT
    if not cleaned:
        logger.debug(f"Symbol '{raw_symbol}' resulted in empty cleaned string")
        return ''
    
    normalized = f"{cleaned}-USDT"
    logger.debug(f"Normalized '{raw_symbol}' -> '{normalized}'")
    return normalized


def validate_symbol_format(symbol: str) -> bool:
    """
    Validate that a symbol follows the BingX USDT-M Swap V2 format.
    
    CRITICAL v4.4 - NUMERIC SYMBOLS (Prompt Part 1):
    Must accept symbols that START with numbers like 4-USDT, 1000PEPE-USDT.
    Pattern: [A-Z0-9]+-USDT
    
    Args:
        symbol: Symbol to validate
        
    Returns:
        True if format is correct (BASE-USDT with alphanumeric base), False otherwise
    """
    if not symbol:
        return False
    
    # Pattern now accepts alphanumeric including starting with numbers
    # Per prompt Part 1: [A-Z0-9]+-USDT
    pattern = r'^[A-Z0-9]+-USDT$'
    is_valid = bool(re.match(pattern, symbol.upper()))
    
    if not is_valid:
        logger.debug(f"Symbol '{symbol}' failed format validation")
    
    return is_valid


def extract_symbol_from_various_formats(text: str) -> Optional[str]:
    """
    Extract symbol from various text formats and normalize it.
    
    CRITICAL v4.4 - NUMERIC SYMBOLS (Prompt Part 1 - Mandatory Bug Fix):
    Parser MUST:
    - Parse signals like COIN NAME: 4(USDT)
    - Accept formats: 4(USDT), 4USDT, 4-USDT, BTCUSDT
    - Normalize signal text: uppercase; replace parentheses with nothing; remove spaces
    - Extract symbol via boundary-delimited pattern
    - Normalize to BingX format: BTCUSDT -> BTC-USDT; 4USDT -> 4-USDT
    - Validate symbol against cached BingX contracts (done by caller)
    
    Supported formats:
    - COIN NAME: 4(USDT) or COIN NAME: 4-USDT or COIN NAME: 4USDT
    - #SYMBOL/USDT
    - SYMBOL(USDT)
    - SYMBOLUSDT
    - $SYMBOL
    - SYMBOL-USDT (already normalized)
    - 4USDT, 1000PEPE-USDT, 1INCH-USDT (numeric symbols)
    
    Args:
        text: Text containing symbol information
        
    Returns:
        Normalized symbol in BASE-USDT format, or None if not found
    """
    if not text:
        return None
        
    # Step 1: Normalize signal text per prompt Part 1
    # - Uppercase
    # - Replace parentheses with nothing
    # - Remove extra spaces (but keep structure)
    normalized_text = text.upper()
    
    # ════════════════════════════════════════════════════════════════════════════
    # Pattern 1: COIN NAME: format (highest priority)
    # ════════════════════════════════════════════════════════════════════════════
    # Examples:
    # - "COIN NAME: 4(USDT)" -> "4-USDT"
    # - "COIN NAME: 1000LUNC(USDT)" -> "1000LUNC-USDT"  
    # - "COIN NAME: THE (USDT)" -> "THE-USDT"
    # - "COIN NAME: BTC-USDT" -> "BTC-USDT"
    coin_name_patterns = [
        # COIN NAME: X(USDT) or COIN NAME: X (USDT)
        r"COIN\s*NAME\s*[:\-]?\s*([A-Z0-9]+)\s*\(?USDT?\)?",
        # COIN NAME: X-USDT (already has dash)
        r"COIN\s*NAME\s*[:\-]?\s*([A-Z0-9]+)-USDT",
        # COIN NAME: XUSDT (no separator)
        r"COIN\s*NAME\s*[:\-]?\s*([A-Z0-9]+)USDT",
    ]
    
    for pattern in coin_name_patterns:
        match = re.search(pattern, normalized_text, re.IGNORECASE)
        if match:
            base_symbol = match.group(1).upper()
            normalized = f"{base_symbol}-USDT"
            if validate_symbol_format(normalized):
                logger.debug(f"Extracted COIN NAME symbol: '{normalized}'")
                return normalized
    
    # ════════════════════════════════════════════════════════════════════════════
    # Pattern 2: #SYMBOL/USDT or SYMBOL/USDT format
    # ════════════════════════════════════════════════════════════════════════════
    slash_pattern = r"#?([A-Z0-9]+)\s*/\s*USDT"
    match = re.search(slash_pattern, normalized_text, re.IGNORECASE)
    if match:
        base_symbol = match.group(1).upper()
        normalized = f"{base_symbol}-USDT"
        if validate_symbol_format(normalized):
            logger.debug(f"Extracted slash-format symbol: '{normalized}'")
            return normalized
    
    # ════════════════════════════════════════════════════════════════════════════
    # Pattern 3: SYMBOL(USDT) format (with parentheses)
    # ════════════════════════════════════════════════════════════════════════════
    paren_pattern = r"\b([A-Z0-9]+)\s*\(\s*USDT\s*\)"
    match = re.search(paren_pattern, normalized_text, re.IGNORECASE)
    if match:
        base_symbol = match.group(1).upper()
        normalized = f"{base_symbol}-USDT"
        if validate_symbol_format(normalized):
            logger.debug(f"Extracted parentheses-format symbol: '{normalized}'")
            return normalized
    
    # ════════════════════════════════════════════════════════════════════════════
    # Pattern 4: Already normalized SYMBOL-USDT format
    # ════════════════════════════════════════════════════════════════════════════
    dash_pattern = r"\b([A-Z0-9]+)-USDT\b"
    match = re.search(dash_pattern, normalized_text, re.IGNORECASE)
    if match:
        base_symbol = match.group(1).upper()
        normalized = f"{base_symbol}-USDT"
        if validate_symbol_format(normalized):
            logger.debug(f"Extracted dash-format symbol: '{normalized}'")
            return normalized
    
    # ════════════════════════════════════════════════════════════════════════════
    # Pattern 5: SYMBOLUSDT format (no separator - common in signals)
    # ════════════════════════════════════════════════════════════════════════════
    # Examples: 4USDT, BTCUSDT, 1INCHUSDT, 1000PEPEUSDT
    # CRITICAL: Must handle numeric-only base tokens like "4" in "4USDT"
    concat_pattern = r"\b([A-Z0-9]+)USDT\b"
    match = re.search(concat_pattern, normalized_text, re.IGNORECASE)
    if match:
        base_symbol = match.group(1).upper()
        # Skip if base is just "USDT" (would create USDT-USDT)
        if base_symbol != "USDT" and base_symbol:
            normalized = f"{base_symbol}-USDT"
            if validate_symbol_format(normalized):
                logger.debug(f"Extracted concat-format symbol: '{normalized}'")
                return normalized
    
    # ════════════════════════════════════════════════════════════════════════════
    # Pattern 6: $SYMBOL format
    # ════════════════════════════════════════════════════════════════════════════
    dollar_pattern = r"\$([A-Z0-9]+)"
    match = re.search(dollar_pattern, normalized_text, re.IGNORECASE)
    if match:
        base_symbol = match.group(1).upper()
        normalized = f"{base_symbol}-USDT"
        if validate_symbol_format(normalized):
            logger.debug(f"Extracted dollar-format symbol: '{normalized}'")
            return normalized
    
    # ════════════════════════════════════════════════════════════════════════════
    # Pattern 7: #SYMBOL format (hashtag without /USDT)
    # ════════════════════════════════════════════════════════════════════════════
    hashtag_pattern = r"#([A-Z0-9]+)"
    match = re.search(hashtag_pattern, normalized_text, re.IGNORECASE)
    if match:
        base_symbol = match.group(1).upper()
        # Skip if already has USDT suffix (handled above)
        if not base_symbol.endswith('USDT'):
            normalized = f"{base_symbol}-USDT"
            if validate_symbol_format(normalized):
                logger.debug(f"Extracted hashtag-format symbol: '{normalized}'")
                return normalized
    
    # ════════════════════════════════════════════════════════════════════════════
    # Fallback: Try the comprehensive numeric pattern
    # ════════════════════════════════════════════════════════════════════════════
    match = NUMERIC_SYMBOL_PATTERN.search(normalized_text)
    if match:
        raw_match = match.group(1).upper()
        # Ensure dash format
        if '-' not in raw_match:
            # Insert dash before USDT
            normalized = raw_match.replace('USDT', '-USDT')
        else:
            normalized = raw_match
        
        if validate_symbol_format(normalized):
            logger.debug(f"Extracted numeric symbol (fallback): '{normalized}'")
            return normalized
    
    logger.debug(f"No valid symbol found in text: {text[:100]}...")
    return None


# Export the main functions for backward compatibility
__all__ = [
    'normalize_symbol',
    'normalize_signal_text',
    'validate_symbol_format', 
    'extract_symbol_from_various_formats'
]
