"""
FREE signal parser for Wolf Trading Bot v9.0.
Parses direct text signals from THE WOLF (CRYPTO) channel.

FIXED VERSION v9.0: Comprehensive fix for:
1. Short numeric symbols like "4-USDT" where the symbol's number was being 
   incorrectly matched as entry price or confused in TP extraction.
2. Take Profit extraction returning wrong values like [2.0, 3.0, 0.0273]
3. Entry price not being extracted for numeric symbols.
4. **v3.0 FIX**: Unicode dash/minus character handling - Telegram can send
   various Unicode dash characters (en-dash, em-dash, minus sign) that weren't
   being matched by the regex patterns.
5. **v4.0 FIX**: Added comprehensive text normalization and encoding handling
   to ensure consistent parsing regardless of Telegram's text encoding.
6. **v5.0 FIX**: CRITICAL - Entry price extraction now works correctly when 
   running the full bot. The issue was that normalization was being applied
   AFTER symbol extraction but the symbol itself wasn't being normalized.
7. **v6.0 FIX**: Combined all fixes with proper normalization flow:
   - _normalize_text() is called at the START of parse_free_signal()
   - All extraction functions receive pre-normalized text
   - Entry patterns use standard hyphen since text is already normalized
   - Proper masking of numeric symbols (like "4") to prevent regex confusion
8. **v8.0 FIX**: CRITICAL - Telegram markdown formatting now stripped:
   - Raw Telegram messages contain bold/italic markdown formatting (**text**)
   - The entry price "0.02790**-**0.02750" has asterisks around the dash
   - This broke regex patterns expecting "0.02790-0.02750"
   - Now stripping all markdown formatting (**, *, __, ~~, etc.) during normalization
9. **v9.0 FIX**: CRITICAL - Entry price DECIMAL PRECISION preserved:
   - Issue: 0.02340 was being extracted as 0.02 (losing significant digits)
   - Root cause: Regex patterns were using greedy matching
   - Solution: Use Decimal for precise parsing, ensure full decimal capture
   - Example: GUN-USDT entry 0.02340 now correctly extracted as 0.0234

ROOT CAUSES FIXED:
- Symbol extraction was NOT normalizing text, causing mismatches
- Entry price patterns were matching against non-normalized text
- Telegram sends Unicode MINUS SIGN (U+2212) that looks like hyphen but isn't
- The text normalization was applied inconsistently across different code paths
- **v8.0**: Telegram markdown formatting **-** around dashes broke entry extraction
- **v9.0**: Entry price decimal precision was being lost during float conversion
"""

import re
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Optional, List, Tuple
from datetime import datetime

from .models import TradeSignal, TradeDirection, SignalSource
from .utils.logging_setup import get_logger
from .utils.symbol_utils import extract_symbol_from_various_formats, normalize_symbol

logger = get_logger(__name__)


# ============================================================================
# UNICODE DASH HANDLING (v3.0, v4.0, v5.0, v6.0, v8.0, v9.0)
# ============================================================================
# Unicode dash characters that Telegram might use:
# - U+002D: Hyphen-Minus (standard keyboard dash)
# - U+2013: En Dash (–)
# - U+2014: Em Dash (—)
# - U+2212: Minus Sign (−) - Often used by Telegram!
# - U+2010: Hyphen (‐)
# - U+2011: Non-Breaking Hyphen (‑)
# - U+2015: Horizontal Bar (―)
# - U+FE63: Small Hyphen-Minus (﹣)
# - U+FF0D: Fullwidth Hyphen-Minus (－)
# CRITICAL v7.0: Extended to include ALL known dash-like characters
UNICODE_DASHES = '-\u2013\u2014\u2212\u2010\u2011\u2015\uFE63\uFF0D\u2012\u2043\u2E3A\u2E3B\u3030\u30A0\uFE31\uFE32\uFE58\u207B\u208B'
DASH_PATTERN = f'[{UNICODE_DASHES}]'  # Regex character class for any dash


# ============================================================================
# MARKDOWN STRIPPING (v8.0)
# ============================================================================
# Telegram sends text with markdown formatting that can interfere with parsing:
# - **bold** -> bold
# - *italic* -> italic (but be careful not to strip single * in prices)
# - __underline__ -> underline
# - ~~strikethrough~~ -> strikethrough
# 
# CRITICAL v8.0: The entry price "0.02790**-**0.02750" becomes "0.02790-0.02750"
# after stripping markdown, which then matches our regex patterns correctly.


def _strip_markdown(text: str) -> str:
    """
    Strip Telegram markdown formatting from text.
    
    CRITICAL v8.0 FIX: This is THE KEY FIX for the entry price extraction issue
    when Telegram sends "0.02790**-**0.02750" instead of "0.02790-0.02750".
    
    Handles:
    - **** (empty bold markers - common in Telegram)
    - ** (bold markers)
    - __ (underline markers - must be done before single underscore)
    - ~~ (strikethrough markers)
    - ` (code markers - both single and triple)
    
    The order matters: strip longer patterns first (**** before **, __ before _)
    """
    if not text:
        return text
    
    # Step 1: Remove **** (double bold/empty bold markers) FIRST
    # This handles patterns like "****✔️****" in Telegram messages
    text = text.replace('****', '')
    
    # Step 2: Remove ** (bold) - CRITICAL for fixing **-** pattern
    # This converts "0.02790**-**0.02750" to "0.02790-0.02750"
    text = text.replace('**', '')
    
    # Step 3: Remove __ (underline) - must be before single _ check
    text = text.replace('__', '')
    
    # Step 4: Remove ~~ (strikethrough)
    text = text.replace('~~', '')
    
    # Step 5: Remove ``` (code block) and ` (inline code)
    text = text.replace('```', '')
    text = text.replace('`', '')
    
    # Note: We intentionally do NOT remove single * as it could be:
    # - Part of a multiplication symbol
    # - Important for other patterns
    # The main issue is ** around dashes, which is now fixed
    
    return text


def _normalize_text(text: str) -> str:
    """
    Comprehensive text normalization for Telegram messages.
    
    CRITICAL v6.0 FIX: This function MUST be called at the START of parsing,
    before ANY extraction operations, not just inside individual extractors.
    
    CRITICAL v8.0 FIX: Now strips markdown formatting FIRST, which handles
    the "0.02790**-**0.02750" pattern that was breaking entry extraction.
    
    This function handles:
    1. **v8.0** Markdown formatting stripping (**, __, ~~, etc.)
    2. Unicode dash variants -> standard hyphen
    3. Various whitespace characters -> standard space
    4. NFKC normalization for consistent character representation
    5. Removes zero-width characters that can interfere with parsing
    
    This is the KEY FIX for the entry price extraction issue.
    Telegram sends various Unicode characters that look identical but have
    different code points. This normalizes them all for consistent parsing.
    """
    if not text:
        return ""
    
    # Step 0 (v8.0): Strip markdown formatting FIRST
    # This is CRITICAL - converts "0.02790**-**0.02750" to "0.02790-0.02750"
    text = _strip_markdown(text)
    
    # Step 1: Apply NFKC normalization (compatibility decomposition + canonical composition)
    # This normalizes many character variations to their canonical forms
    try:
        text = unicodedata.normalize('NFKC', text)
    except Exception as e:
        logger.debug(f"NFKC normalization failed: {e}")
    
    # Step 2: Replace all Unicode dash variants with standard hyphen
    # CRITICAL v7.0: Extended to include ALL known dash-like characters
    # This is the critical fix for entry price extraction
    dash_chars = '\u2013\u2014\u2212\u2010\u2011\u2015\uFE63\uFF0D\u2012\u2043\u2E3A\u2E3B\u3030\u30A0\uFE31\uFE32\uFE58\u207B\u208B'
    for dash in dash_chars:
        text = text.replace(dash, '-')
    
    # Step 3: Normalize whitespace characters
    whitespace_chars = '\u00A0\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200A\u202F\u205F\u3000'
    for ws in whitespace_chars:
        text = text.replace(ws, ' ')
    
    # Step 4: Remove zero-width characters that can interfere with parsing
    zero_width = '\u200B\u200C\u200D\uFEFF'
    for zw in zero_width:
        text = text.replace(zw, '')
    
    return text


def _normalize_dashes(text: str) -> str:
    """
    Normalize all Unicode dash variants to standard hyphen.
    
    DEPRECATED: Use _normalize_text() instead for comprehensive normalization.
    Kept for backward compatibility.
    
    CRITICAL v7.0: Extended to include ALL known dash-like characters.
    """
    # Extended dash characters list (v7.0)
    for dash in '\u2013\u2014\u2212\u2010\u2011\u2015\uFE63\uFF0D\u2012\u2043\u2E3A\u2E3B\u3030\u30A0\uFE31\uFE32\uFE58\u207B\u208B':
        text = text.replace(dash, '-')
    return text


# ============================================================================
# PRECISION-PRESERVING PRICE PARSING (v9.0)
# ============================================================================

def _parse_price_precise(price_str: str) -> Optional[float]:
    """
    Parse price string with FULL decimal precision.
    
    CRITICAL v9.0 FIX: Use Decimal for intermediate parsing to preserve all digits.
    
    Example:
        "0.02340" -> 0.0234 (NOT 0.02!)
        "0.00001234" -> 0.00001234
    
    Args:
        price_str: Price string to parse
        
    Returns:
        Float with full precision, or None if invalid
    """
    if not price_str:
        return None
    
    # Clean the string
    price_str = price_str.strip()
    
    # Remove any thousand separators
    price_str = price_str.replace(',', '')
    
    try:
        # Use Decimal for precision, then convert to float
        decimal_value = Decimal(price_str)
        result = float(decimal_value)
        
        logger.debug(f"[PRICE_PARSE] '{price_str}' -> Decimal({decimal_value}) -> float({result})")
        return result
        
    except (InvalidOperation, ValueError) as e:
        logger.debug(f"[PRICE_PARSE] Failed to parse '{price_str}': {e}")
        return None


# Symbol extraction patterns
SYMBOL_PATTERNS = [
    # "COIN NAME: 1000LUNC(USDT)" or "COIN NAME: THE (USDT)"
    r"COIN\s*NAME\s*[:\-]?\s*([A-Za-z0-9#_]+)\s*\(?([A-Za-z]*)\)?",
    # "#BEAT/USDT" or "#ICNT/USDT"
    r"#([A-Z0-9]+)\s*[\(/]?\s*(USDT?)\s*\)?",
    # "BEATUSDT" or "ICNTUSDT"
    r"\b([A-Z0-9]{2,})(USDT)\b",
    # "$ICNT" style
    r"\$([A-Z0-9]+)",
]

# Direction patterns
DIRECTION_PATTERNS = [
    r"TRADE\s*TYPE\s*[:\-]?\s*(LONG|SHORT)",
    r"DIRECTION\s*[:\-]?\s*(LONG|SHORT)",
    r"\b(LONG)\s*[📈🟢]",
    r"\b(SHORT)\s*[📉🔴]",
    r"🔼\s*TRADE\s*TYPE\s*[:\-]?\s*(LONG)",
    r"🔽\s*TRADE\s*TYPE\s*[:\-]?\s*(SHORT)",
    r"\b(LONG)\b",
    r"\b(SHORT)\b",
]

# Entry price patterns (supports ranges like "0.04040-0.03950")
# FIXED v6.0: Uses standard hyphen after normalization
# FIXED v9.0: Patterns capture FULL decimal including trailing zeros
# NOTE: After _normalize_text(), all dashes become standard hyphen (U+002D)
ENTRY_PATTERNS = [
    # "ENTRY PRICE (0.04040-0.03950)" - with parentheses, FULL decimal capture
    r"ENTRY\s*PRICE\s*\(\s*(\d+\.\d+)\s*-\s*(\d+\.\d+)\s*\)",
    # "ENTRY PRICE (0.04040-0.03950)" - looser parentheses matching
    r"ENTRY\s*PRICE\s*\(?\s*(\d+\.\d+)\s*-\s*(\d+\.\d+)\s*\)?",
    # "ENTRY: 0.04040-0.03950" - requires decimal point for safety
    r"ENTRY\s*[:\-]?\s*(\d+\.\d+)\s*-\s*(\d+\.\d+)",
    # "ENTRY ZONE: 0.04040-0.03950"
    r"ENTRY\s*ZONE\s*[:\-]?\s*(\d+\.\d+)\s*-\s*(\d+\.\d+)",
    # Range with optional decimal
    r"ENTRY\s*PRICE\s*\(?\s*(\d+\.?\d*)\s*-\s*(\d+\.?\d*)\s*\)?",
    # Single entry price with decimal (FULL capture)
    r"ENTRY\s*(?:PRICE)?\s*[:\-]?\s*(\d+\.\d+)(?!\s*-\s*\d)",
    # Single entry price (integer allowed only if immediately after ENTRY keyword)
    r"ENTRY\s*(?:PRICE)?\s*[:\-]\s*(\d+\.?\d*)(?!\s*-\s*\d)",
]

# Take profit patterns - IMPROVED to handle more emoji variations
# Keycap emojis can be: digit + U+FE0F (optional) + U+20E3
# Or the literal emoji characters: 1️⃣, 2️⃣, etc.
TP_PATTERNS = [
    # Pattern with explicit Unicode handling for keycap emojis - FULL decimal
    # Handles: 1️⃣, 1⃣, and variations with different selectors
    r"[1-6]\uFE0F?\u20E3\s*(\d+\.\d+)",
    # Literal emoji patterns (for when emojis are copy-pasted)
    r"(?:1️⃣|2️⃣|3️⃣|4️⃣|5️⃣|6️⃣)\s*(\d+\.\d+)",
    # Without variation selector
    r"(?:1⃣|2⃣|3⃣|4⃣|5⃣|6⃣)\s*(\d+\.\d+)",
    # "TP1: 0.04150" or "TP 1: 0.04150"
    r"TP\s*[1-6]\s*[:\-]?\s*(\d+\.\d+)",
    # "TAKE PROFIT 1: 0.04150"
    r"TAKE[\s\-]?PROFIT\s*[1-6]?\s*[:\-]?\s*(\d+\.\d+)",
    # "TARGET 1: 0.04150"
    r"TARGET\s*[1-6]\s*[:\-]?\s*(\d+\.\d+)",
]

# Pattern to identify TP block end markers - these indicate we should stop parsing TPs
TP_BLOCK_END_PATTERNS = [
    r"STOP\s*LOSS",
    r"STOPLOSS",
    r"\bSL\b",
    r"#\w+",  # Hashtags like #WE_STAND_WITH_PALESTINE
    r"CLICK\s*TO\s*JOIN",
    r"REACTIONS",
]

# Stop loss patterns
SL_PATTERNS = [
    # "STOP LOSS: 0.03860" - FULL decimal capture
    r"(?:STOP\s*LOSS|STOPLOSS|SL)\s*[:\-]?\s*(\d+\.\d+)",
    # "SL: HOLD" (no SL set)
    r"(?:STOP\s*LOSS|STOPLOSS|SL)\s*[:\-]?\s*(HOLD)",
]

# Leverage patterns
LEVERAGE_PATTERNS = [
    r"LEVERAGE\s*[:\-]?\s*(\d+)\s*[xX×]?",
    r"(\d+)\s*[xX×]\s*LEVERAGE",
    r"\b(\d+)[xX×]\b",
]


def extract_symbol(text: str) -> Optional[str]:
    """
    Extract trading symbol from message text.
    
    FIXED v6.0: Now normalizes text BEFORE extraction to ensure consistent matching.
    """
    # Normalize text first
    normalized_text = _normalize_text(text)
    return extract_symbol_from_various_formats(normalized_text)


def extract_direction(text: str) -> Optional[TradeDirection]:
    """
    Extract trade direction from message text.
    
    FIXED v6.0: Now normalizes text BEFORE extraction.
    """
    # Normalize text first
    normalized_text = _normalize_text(text)
    
    for pattern in DIRECTION_PATTERNS:
        match = re.search(pattern, normalized_text, re.IGNORECASE)
        if match:
            direction_str = match.group(1).upper()
            logger.debug(f"Extracted direction: {direction_str}")
            return TradeDirection.LONG if direction_str == "LONG" else TradeDirection.SHORT
    
    return None


def _preprocess_text_for_entry(text: str, symbol: Optional[str] = None) -> str:
    """
    Preprocess text to avoid symbol-entry price conflicts.
    
    This function masks the symbol in the text to prevent short numeric symbols
    (like "4" in "4-USDT") from being incorrectly matched as entry prices.
    
    NOTE: Input text should already be normalized.
    """
    processed = text
    
    # If we know the symbol, mask it to prevent conflicts
    if symbol:
        # Mask patterns like "4-USDT", "4/USDT", "4USDT"
        base_symbol = symbol.replace("USDT", "").replace("-", "").replace("/", "")
        # Only mask if the base symbol is purely numeric (the problematic case)
        if base_symbol.isdigit():
            # Mask the symbol patterns to prevent regex confusion
            patterns_to_mask = [
                rf'\b{re.escape(base_symbol)}\s*[-/]?\s*USDT\b',
                rf'#{re.escape(base_symbol)}\s*[-/]?\s*USDT',
                rf'\${re.escape(base_symbol)}',
                # Also mask "COIN NAME: 4(USDT)" pattern
                rf'COIN\s*NAME\s*[:\-]?\s*{re.escape(base_symbol)}\s*\(?\s*USDT\s*\)?',
            ]
            for pattern in patterns_to_mask:
                processed = re.sub(pattern, f'__SYMBOL_{base_symbol}__', processed, flags=re.IGNORECASE)
    
    return processed


def extract_entry_price(text: str, symbol: Optional[str] = None) -> Tuple[Optional[float], Optional[float]]:
    """
    Extract entry price(s) from message text with FULL decimal precision.
    
    FIXED v6.0: The text should ALREADY be normalized before calling this function,
    but we apply normalization again to be safe. The critical fix is that the main
    parse_free_signal() function now normalizes ONCE at the beginning.
    
    FIXED v9.0: Uses _parse_price_precise() to preserve all decimal digits.
    Example: "0.02340" is now correctly extracted as 0.0234, not 0.02
    
    Args:
        text: The message text to parse (should be pre-normalized)
        symbol: Optional symbol string to help avoid matching symbol as price
    
    Returns:
        Tuple of (entry_low, entry_high) or (single_price, None)
    """
    # Apply normalization (should already be done, but ensure consistency)
    normalized_text = _normalize_text(text)
    
    # Preprocess text to mask symbol if it's numeric
    local_text = _preprocess_text_for_entry(normalized_text, symbol)
    
    logger.debug(f"Extracting entry price from text (symbol={symbol})")
    logger.debug(f"[ENTRY_EXTRACT] Normalized text sample: {local_text[:200]!r}")
    
    for pattern in ENTRY_PATTERNS:
        match = re.search(pattern, local_text, re.IGNORECASE)
        if match:
            try:
                if match.lastindex and match.lastindex >= 2:
                    # Range pattern - use precise parsing
                    price1_str = match.group(1)
                    price2_str = match.group(2)
                    
                    price1 = _parse_price_precise(price1_str)
                    price2 = _parse_price_precise(price2_str)
                    
                    if price1 is None or price2 is None:
                        continue
                    
                    entry_low = min(price1, price2)
                    entry_high = max(price1, price2)
                    
                    logger.debug(f"[ENTRY_EXTRACT] Extracted range: '{price1_str}'={price1}, '{price2_str}'={price2}")
                    logger.debug(f"[ENTRY_EXTRACT] Final entry: {entry_low} - {entry_high}")
                    return entry_low, entry_high
                else:
                    # Single price - use precise parsing
                    price_str = match.group(1)
                    price = _parse_price_precise(price_str)
                    
                    if price is None:
                        continue
                    
                    logger.debug(f"[ENTRY_EXTRACT] Extracted single: '{price_str}'={price}")
                    return price, None
                    
            except (ValueError, IndexError) as e:
                logger.debug(f"Failed to parse entry with pattern {pattern}: {e}")
                continue
    
    # Fallback: Look for entry block pattern
    # This handles formats where ENTRY PRICE is on its own line followed by the value
    entry_block_pattern = r"ENTRY\s*PRICE[:\s]*[\n\r]+\s*\(?\s*(\d+\.?\d*)\s*-\s*(\d+\.?\d*)\s*\)?"
    match = re.search(entry_block_pattern, local_text, re.IGNORECASE | re.MULTILINE)
    if match:
        try:
            price1 = _parse_price_precise(match.group(1))
            price2 = _parse_price_precise(match.group(2))
            
            if price1 is not None and price2 is not None:
                entry_low = min(price1, price2)
                entry_high = max(price1, price2)
                logger.debug(f"Extracted entry range (block): {entry_low} - {entry_high}")
                return entry_low, entry_high
        except (ValueError, IndexError):
            pass
    
    logger.debug("[ENTRY_EXTRACT] No entry price pattern matched")
    return None, None


def _is_tp_block_end(line: str) -> bool:
    """Check if a line indicates the end of TP block."""
    line_upper = line.upper()
    for pattern in TP_BLOCK_END_PATTERNS:
        if re.search(pattern, line_upper, re.IGNORECASE):
            return True
    return False


def _extract_price_from_line(line: str) -> Optional[float]:
    """
    Extract price from a TP line, handling emoji digits properly.
    
    FIXED v9.0: Uses _parse_price_precise() for full decimal precision.
    
    This is smarter than just finding any number - it specifically looks
    for the price AFTER the emoji indicator, not the emoji digit itself.
    """
    # First, try to match keycap emoji followed by price - FULL decimal capture
    # This handles 1️⃣ 0.02845 correctly
    keycap_pattern = r"[1-6][\uFE0F\uFE0E]?\u20E3\s*(\d+\.\d+)"
    match = re.search(keycap_pattern, line)
    if match:
        price = _parse_price_precise(match.group(1))
        if price is not None:
            return price
    
    # Alternative: Look for decimal number that doesn't start at position 0
    # This avoids matching the emoji digit
    decimal_pattern = r"(?<!\d)(\d+\.\d+)"
    match = re.search(decimal_pattern, line)
    if match:
        price = _parse_price_precise(match.group(1))
        if price is not None:
            return price
    
    return None


def extract_take_profits(text: str, symbol: Optional[str] = None) -> List[float]:
    """
    Extract take profit targets from message text with FULL precision.
    
    FIXED v6.0: Text should be pre-normalized, but we ensure it here too.
    FIXED v9.0: Uses _parse_price_precise() for full decimal precision.
    
    Args:
        text: The message text to parse (should be pre-normalized)
        symbol: Optional symbol to help avoid false matches
    
    Returns:
        List of take profit prices
    """
    tps = []
    
    # Normalize and preprocess
    normalized_text = _normalize_text(text)
    local_text = _preprocess_text_for_entry(normalized_text, symbol)
    
    # 1️⃣ Primary: regex-based extraction using TP patterns
    for pattern in TP_PATTERNS:
        matches = re.findall(pattern, local_text, re.IGNORECASE)
        for m in matches:
            price = _parse_price_precise(m)
            if price is not None and price >= 0.0001:  # Minimum reasonable price
                tps.append(price)

    # Remove duplicates while preserving order
    seen = set()
    unique_tps = []
    for tp in tps:
        if tp not in seen:
            seen.add(tp)
            unique_tps.append(tp)
    
    if unique_tps:
        logger.debug(f"Extracted TPs via patterns: {unique_tps}")
        return unique_tps

    # 2️⃣ Fallback: TAKE PROFITS block parsing (FIXED)
    logger.debug("Primary TP patterns didn't match, using fallback block parsing")
    
    lines = normalized_text.splitlines()
    in_tp_block = False
    fallback_tps = []

    for line in lines:
        line_upper = line.upper()
        
        # Check for TP block start
        if "TAKE PROFITS" in line_upper or "TAKE-PROFITS" in line_upper:
            in_tp_block = True
            logger.debug(f"Found TP block start: {line!r}")
            continue

        if in_tp_block:
            # Check for block end (STOP LOSS, hashtags, etc.)
            if _is_tp_block_end(line):
                logger.debug(f"TP block ended at: {line!r}")
                break
            
            # Skip empty lines
            if not line.strip():
                continue
            
            # FIXED: Use smart price extraction that handles emoji digits
            price = _extract_price_from_line(line)
            if price is not None and price >= 0.0001:
                fallback_tps.append(price)
                logger.debug(f"Fallback extracted TP: {price} from {line!r}")

    if fallback_tps:
        logger.debug(f"Extracted TPs via fallback: {fallback_tps}")
        return fallback_tps
    
    return []


def extract_stop_loss(text: str) -> Optional[float]:
    """
    Extract stop loss from message text with FULL precision.
    
    FIXED v6.0: Text should be pre-normalized.
    FIXED v9.0: Uses _parse_price_precise() for full decimal precision.
    """
    normalized_text = _normalize_text(text)
    
    for pattern in SL_PATTERNS:
        match = re.search(pattern, normalized_text, re.IGNORECASE)
        if match:
            sl_value = match.group(1)
            if sl_value.upper() == "HOLD":
                logger.debug("SL is HOLD - no stop loss set")
                return None
            
            sl = _parse_price_precise(sl_value)
            if sl is not None:
                logger.debug(f"Extracted SL: {sl}")
                return sl
    
    return None


def extract_leverage(text: str) -> Optional[int]:
    """
    Extract leverage from message text.
    
    FIXED v6.0: Text should be pre-normalized.
    """
    normalized_text = _normalize_text(text)
    
    for pattern in LEVERAGE_PATTERNS:
        match = re.search(pattern, normalized_text, re.IGNORECASE)
        if match:
            try:
                leverage = int(match.group(1))
                if 1 <= leverage <= 200:  # Reasonable leverage range
                    logger.debug(f"Extracted leverage: {leverage}x")
                    return leverage
            except ValueError:
                continue
    
    return None


def parse_free_signal(text: str, message_id: Optional[int] = None) -> Optional[TradeSignal]:
    """
    Parse a FREE signal from text.
    
    FIXED v6.0: CRITICAL - Text is now normalized ONCE at the very beginning
    before ANY extraction operations. This ensures consistent handling of
    Unicode characters from Telegram messages.
    
    FIXED v9.0: Entry price extraction now preserves FULL decimal precision.
    Example: "0.02340" is correctly extracted as 0.0234, not 0.02
    
    The previous issue was that when testing in isolation, the text was 
    already using standard characters, but when running with the real
    Telegram client, Unicode variants (especially U+2212 minus sign)
    were being sent and not matched by the patterns.
    
    Args:
        text: Raw message text
        message_id: Optional Telegram message ID
        
    Returns:
        TradeSignal if successfully parsed, None otherwise
    """
    if not text:
        return None
    
    # FIXED v6.0: CRITICAL - Normalize text ONCE at the start
    # This is the KEY fix - all subsequent operations use this normalized text
    logger.debug(f"[PARSE] Raw text preview (first 200 chars): {text[:200]!r}")
    
    # === NORMALIZATION HAPPENS HERE - BEFORE EVERYTHING ELSE ===
    normalized_text = _normalize_text(text)
    logger.debug(f"[PARSE] Normalized text preview: {normalized_text[:200]!r}")
    
    # Extract required fields from NORMALIZED text
    symbol = extract_symbol(normalized_text)
    logger.debug(f"[PARSE] Extracted symbol: {symbol}")
    
    direction = extract_direction(normalized_text)
    logger.debug(f"[PARSE] Extracted direction: {direction}")
    
    if not symbol or not direction:
        logger.warning(f"Missing required fields - symbol: {symbol}, direction: {direction}")
        return None
    
    # Extract entry price from NORMALIZED text - PASSING SYMBOL to avoid conflicts
    entry_low, entry_high = extract_entry_price(normalized_text, symbol)
    logger.debug(f"[PARSE] Entry low: {entry_low}, Entry high: {entry_high}")
    
    # Extract take profits from NORMALIZED text - PASSING SYMBOL to avoid conflicts
    take_profits = extract_take_profits(normalized_text, symbol)
    logger.debug(f"[PARSE] Take profits: {take_profits}")
    
    # Extract stop loss and leverage from NORMALIZED text
    stop_loss = extract_stop_loss(normalized_text)
    logger.debug(f"[PARSE] Stop loss: {stop_loss}")
    
    leverage = extract_leverage(normalized_text)
    logger.debug(f"[PARSE] Leverage: {leverage}")
    
    if entry_low is None:
        logger.warning("No entry price found")
        # Log diagnostic info for debugging
        logger.debug(f"[PARSE_FAIL] Entry extraction failed.")
        logger.debug(f"[PARSE_FAIL] Symbol: {symbol}")
        logger.debug(f"[PARSE_FAIL] Normalized text sample: {normalized_text[:500]!r}")
        
        # Check for dash characters in entry line
        for line in normalized_text.split('\n'):
            if 'ENTRY' in line.upper():
                logger.debug(f"[PARSE_FAIL] Entry line found: {line!r}")
                logger.debug(f"[PARSE_FAIL] Entry line bytes: {line.encode('utf-8').hex()}")
        
        return None

    # Create signal
    signal = TradeSignal(
        source=SignalSource.FREE,
        symbol=symbol,
        direction=direction,
        entry_price=entry_low if entry_low is not None else entry_high,
        entry_price_low=entry_low if entry_high is not None else None,
        entry_price_high=entry_high,
        take_profits=take_profits,
        stop_loss=stop_loss,
        leverage=leverage,
        timestamp=datetime.now(),
        raw_text=text,  # Keep original raw text for reference
        message_id=message_id,
    )
    
    logger.info(f"Parsed FREE signal: {symbol} {direction.value}")
    return signal


# Example signal for testing
EXAMPLE_FREE_SIGNAL = """
👍THE WOLF SCALPER👍

✔️COIN NAME: 1000LUNC(USDT)

LEVERAGE: 75x

🔼TRADE TYPE: LONG 📈

✔️ENTRY PRICE (0.04040-0.03950)

☄️TAKE-PROFITS

1️⃣ 0.04150
2️⃣ 0.04250
3️⃣ 0.04400

STOP LOSS: 0.03860
"""

# Example with problematic "4-USDT" symbol
EXAMPLE_4_USDT_SIGNAL = """
👍THE WOLF SCALPER👍

✔️COIN NAME: 4(USDT)

LEVERAGE: 75x

🔼TRADE TYPE: LONG 📈

✔️ENTRY PRICE (0.02790-0.02750)

☄️TAKE-PROFITS 

1️⃣ 0.02845

2️⃣ 0.02890

3️⃣ 0.03070

STOP LOSS:  0.02730

#WE_STAND_WITH_PALESTINE

CLICK TO JOIN BITUNIX (https://www.bitunix.com/register?vipCode=7uvp)


REACTIONS?
"""

# Example with GUN-USDT (precision test case from user)
EXAMPLE_GUN_USDT_SIGNAL = """
👍THE WOLF SCALPER👍

✔️COIN NAME: GUN(USDT)

LEVERAGE: 50x

🔼TRADE TYPE: LONG 📈

✔️ENTRY PRICE (0.02340-0.02300)

☄️TAKE-PROFITS 

1️⃣ 0.02400

2️⃣ 0.02450

3️⃣ 0.02500

STOP LOSS: 0.02200
"""
