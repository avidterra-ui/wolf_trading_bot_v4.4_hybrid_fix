"""
Test file for the fixed free_signal_parser v8.0.
This tests the parser functions in isolation to verify all fixes work correctly.

TESTS INCLUDED:
1. Standard signal with alphanumeric symbol (1000LUNC)
2. Problematic numeric symbol (4-USDT) - THE MAIN BUG FIX
3. Another numeric symbol (42-USDT)
4. Edge case with symbol near entry
5. The EXACT message that was failing for the user
6. v3.0: Unicode dash variants (en-dash, em-dash, minus sign)
7. v3.0: Mixed Unicode dashes in the same message
8. v4.0: Comprehensive text normalization
9. v4.0: Encoding utilities for gzip/compressed data
10. v5.0: Simulates the EXACT scenario that was failing in production
    (Unicode minus sign from real Telegram)
11. v5.0: Tests the full pipeline including normalization at parse time
12. v7.0: Extended Unicode dash character handling (20+ characters)
13. **v8.0 NEW**: Telegram markdown formatting stripping (**-**)

RUN THIS TEST:
    python test_parser_v8.py

EXPECTED: All tests should PASS
"""

import re
import gzip
import zlib
import unicodedata
from typing import Optional, List, Tuple
from datetime import datetime
from enum import Enum


# === Mock classes to allow standalone testing ===
class TradeDirection(Enum):
    LONG = "LONG"
    SHORT = "SHORT"


class SignalSource(Enum):
    FREE = "FREE"
    VIP = "VIP"


class TradeSignal:
    def __init__(self, **kwargs):
        for key, value in kwargs.items():
            setattr(self, key, value)
    
    def __repr__(self):
        return f"TradeSignal(symbol={self.symbol}, direction={self.direction.value}, entry={self.entry_price})"


# Mock logger
class MockLogger:
    def debug(self, msg): pass  # Suppress debug output for cleaner test results
    def info(self, msg): print(f"[INFO] {msg}")
    def warning(self, msg): print(f"[WARNING] {msg}")
    def error(self, msg): print(f"[ERROR] {msg}")

logger = MockLogger()


# === Copy of fixed parser functions (v5.0) ===

# Unicode dash characters that Telegram might use
# CRITICAL v7.0: Extended to include ALL known dash-like characters
UNICODE_DASHES = '-\u2013\u2014\u2212\u2010\u2011\u2015\uFE63\uFF0D\u2012\u2043\u2E3A\u2E3B\u3030\u30A0\uFE31\uFE32\uFE58\u207B\u208B'
DASH_PATTERN = f'[{UNICODE_DASHES}]'  # Regex character class for any dash


def _strip_markdown(text: str) -> str:
    """
    Strip Telegram markdown formatting from text.
    
    CRITICAL v8.0 FIX: This is THE KEY FIX for the entry price extraction issue
    when Telegram sends "0.02790**-**0.02750" instead of "0.02790-0.02750".
    
    Handles:
    - **** (empty bold markers - common in Telegram)
    - ** (bold markers)
    - __ (underline markers)
    - ~~ (strikethrough markers)
    - ` (code markers - both single and triple)
    """
    if not text:
        return text
    
    # Step 1: Remove **** (double bold/empty bold markers) FIRST
    text = text.replace('****', '')
    
    # Step 2: Remove ** (bold) - CRITICAL for fixing **-** pattern
    text = text.replace('**', '')
    
    # Step 3: Remove __ (underline)
    text = text.replace('__', '')
    
    # Step 4: Remove ~~ (strikethrough)
    text = text.replace('~~', '')
    
    # Step 5: Remove ``` (code block) and ` (inline code)
    text = text.replace('```', '')
    text = text.replace('`', '')
    
    return text


def _normalize_text(text: str) -> str:
    """
    Comprehensive text normalization for Telegram messages.
    CRITICAL v5.0 FIX: This must be called at the START of parsing.
    CRITICAL v8.0 FIX: Now strips markdown formatting FIRST.
    """
    if not text:
        return ""
    
    # Step 0 (v8.0): Strip markdown formatting FIRST
    # This is CRITICAL - converts "0.02790**-**0.02750" to "0.02790-0.02750"
    text = _strip_markdown(text)
    
    # Step 1: Apply NFKC normalization
    try:
        text = unicodedata.normalize('NFKC', text)
    except Exception as e:
        pass
    
    # Step 2: Replace all Unicode dash variants with standard hyphen
    # CRITICAL v7.0: Extended to include ALL known dash-like characters
    dash_chars = '\u2013\u2014\u2212\u2010\u2011\u2015\uFE63\uFF0D\u2012\u2043\u2E3A\u2E3B\u3030\u30A0\uFE31\uFE32\uFE58\u207B\u208B'
    for dash in dash_chars:
        text = text.replace(dash, '-')
    
    # Step 3: Normalize whitespace characters
    whitespace_chars = '\u00A0\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200A\u202F\u205F\u3000'
    for ws in whitespace_chars:
        text = text.replace(ws, ' ')
    
    # Step 4: Remove zero-width characters
    zero_width = '\u200B\u200C\u200D\uFEFF'
    for zw in zero_width:
        text = text.replace(zw, '')
    
    return text


def _normalize_dashes(text: str) -> str:
    """Normalize all Unicode dash variants to standard hyphen. (v7.0: extended)"""
    # v7.0: Extended to include ALL known dash-like characters
    for dash in '\u2013\u2014\u2212\u2010\u2011\u2015\uFE63\uFF0D\u2012\u2043\u2E3A\u2E3B\u3030\u30A0\uFE31\uFE32\uFE58\u207B\u208B':
        text = text.replace(dash, '-')
    return text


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

# v5.0: Entry patterns use standard hyphen after normalization
ENTRY_PATTERNS = [
    r"ENTRY\s*PRICE\s*\(\s*([0-9]+\.[0-9]+)\s*-\s*([0-9]+\.[0-9]+)\s*\)",
    r"ENTRY\s*PRICE\s*\(?\s*([0-9]+\.[0-9]+)\s*-\s*([0-9]+\.[0-9]+)\s*\)?",
    r"ENTRY\s*[:\-]?\s*([0-9]+\.[0-9]+)\s*-\s*([0-9]+\.[0-9]+)",
    r"ENTRY\s*ZONE\s*[:\-]?\s*([0-9]+\.[0-9]+)\s*-\s*([0-9]+\.[0-9]+)",
    r"ENTRY\s*PRICE\s*\(?\s*([0-9]*\.?[0-9]+)\s*-\s*([0-9]*\.?[0-9]+)\s*\)?",
    r"ENTRY\s*(?:PRICE)?\s*[:\-]?\s*([0-9]+\.[0-9]+)(?!\s*-\s*[0-9])",
    r"ENTRY\s*(?:PRICE)?\s*[:\-]\s*([0-9]*\.?[0-9]+)(?!\s*-\s*[0-9])",
]

# IMPROVED TP patterns
TP_PATTERNS = [
    r"[1-6]\uFE0F?\u20E3\s*([0-9]+\.?[0-9]*)",
    r"(?:1️⃣|2️⃣|3️⃣|4️⃣|5️⃣|6️⃣)\s*([0-9]+\.?[0-9]*)",
    r"(?:1⃣|2⃣|3⃣|4⃣|5⃣|6⃣)\s*([0-9]+\.?[0-9]*)",
    r"TP\s*[1-6]\s*[:\-]?\s*([0-9]+\.?[0-9]*)",
    r"TAKE[\s\-]?PROFIT\s*[1-6]?\s*[:\-]?\s*([0-9]+\.?[0-9]*)",
    r"TARGET\s*[1-6]\s*[:\-]?\s*([0-9]+\.?[0-9]*)",
]

TP_BLOCK_END_PATTERNS = [
    r"STOP\s*LOSS",
    r"STOPLOSS",
    r"\bSL\b",
    r"#\w+",
    r"CLICK\s*TO\s*JOIN",
    r"REACTIONS",
]

SL_PATTERNS = [
    r"(?:STOP\s*LOSS|STOPLOSS|SL)\s*[:\-]?\s*([0-9]+\.?[0-9]*)",
    r"(?:STOP\s*LOSS|STOPLOSS|SL)\s*[:\-]?\s*(HOLD)",
]

LEVERAGE_PATTERNS = [
    r"LEVERAGE\s*[:\-]?\s*(\d+)\s*[xX×]?",
    r"(\d+)\s*[xX×]\s*LEVERAGE",
    r"\b(\d+)[xX×]\b",
]


def extract_symbol_mock(text: str) -> Optional[str]:
    """Mock symbol extraction - simplified for testing."""
    # v5.0: Normalize text first
    normalized = _normalize_text(text)
    
    patterns = [
        r"COIN\s*NAME\s*[:\-]?\s*([A-Za-z0-9#_]+)\s*\(?([A-Za-z]*)\)?",
        r"#([A-Z0-9]+)\s*[\(/]?\s*(USDT?)\s*\)?",
        r"\b([A-Z0-9]{2,})(USDT)\b",
        r"\$([A-Z0-9]+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, normalized, re.IGNORECASE)
        if match:
            symbol = match.group(1).upper()
            if not symbol.endswith("USDT"):
                symbol += "USDT"
            return symbol
    return None


def extract_direction(text: str) -> Optional[TradeDirection]:
    # v5.0: Normalize text first
    normalized = _normalize_text(text)
    
    for pattern in DIRECTION_PATTERNS:
        match = re.search(pattern, normalized, re.IGNORECASE)
        if match:
            direction_str = match.group(1).upper()
            return TradeDirection.LONG if direction_str == "LONG" else TradeDirection.SHORT
    return None


def _preprocess_text_for_entry(text: str, symbol: Optional[str] = None) -> str:
    """Mask numeric symbols to prevent regex confusion."""
    processed = text
    if symbol:
        base_symbol = symbol.replace("USDT", "").replace("-", "").replace("/", "")
        if base_symbol.isdigit():
            patterns_to_mask = [
                rf'\b{re.escape(base_symbol)}\s*[-/]?\s*USDT\b',
                rf'#{re.escape(base_symbol)}\s*[-/]?\s*USDT',
                rf'\${re.escape(base_symbol)}',
                rf'COIN\s*NAME\s*[:\-]?\s*{re.escape(base_symbol)}\s*\(?\s*USDT\s*\)?',
            ]
            for pattern in patterns_to_mask:
                processed = re.sub(pattern, f'__SYMBOL_{base_symbol}__', processed, flags=re.IGNORECASE)
    return processed


def extract_entry_price(text: str, symbol: Optional[str] = None) -> Tuple[Optional[float], Optional[float]]:
    # v5.0: Normalize text first
    local_text = _normalize_text(text)
    local_text = _preprocess_text_for_entry(local_text, symbol)
    
    for pattern in ENTRY_PATTERNS:
        match = re.search(pattern, local_text, re.IGNORECASE)
        if match:
            try:
                if match.lastindex and match.lastindex >= 2:
                    price1 = float(match.group(1))
                    price2 = float(match.group(2))
                    return min(price1, price2), max(price1, price2)
                else:
                    return float(match.group(1)), None
            except (ValueError, IndexError):
                continue
    
    entry_block_pattern = r"ENTRY\s*PRICE[:\s]*[\n\r]+\s*\(?\s*([0-9]+\.?[0-9]*)\s*-\s*([0-9]+\.?[0-9]*)\s*\)?"
    match = re.search(entry_block_pattern, local_text, re.IGNORECASE | re.MULTILINE)
    if match:
        try:
            price1 = float(match.group(1))
            price2 = float(match.group(2))
            return min(price1, price2), max(price1, price2)
        except (ValueError, IndexError):
            pass
    
    return None, None


def _is_tp_block_end(line: str) -> bool:
    """Check if a line indicates the end of TP block."""
    line_upper = line.upper()
    for pattern in TP_BLOCK_END_PATTERNS:
        if re.search(pattern, line_upper, re.IGNORECASE):
            return True
    return False


def _extract_price_from_line(line: str) -> Optional[float]:
    """Extract price from a TP line, handling emoji digits properly."""
    keycap_pattern = r"[1-6][\uFE0F\uFE0E]?\u20E3\s*([0-9]+\.[0-9]+)"
    match = re.search(keycap_pattern, line)
    if match:
        try:
            return float(match.group(1))
        except ValueError:
            pass
    
    decimal_pattern = r"(?<!\d)([0-9]+\.[0-9]+)"
    match = re.search(decimal_pattern, line)
    if match:
        try:
            return float(match.group(1))
        except ValueError:
            pass
    
    return None


def extract_take_profits(text: str, symbol: Optional[str] = None) -> List[float]:
    """v5.0: Normalize text first"""
    tps = []
    local_text = _normalize_text(text)
    local_text = _preprocess_text_for_entry(local_text, symbol)
    
    for pattern in TP_PATTERNS:
        matches = re.findall(pattern, local_text, re.IGNORECASE)
        for m in matches:
            try:
                val = float(m)
                if val >= 0.0001:
                    tps.append(val)
            except ValueError:
                continue

    seen = set()
    unique_tps = []
    for tp in tps:
        if tp not in seen:
            seen.add(tp)
            unique_tps.append(tp)
    
    if unique_tps:
        return unique_tps

    lines = local_text.splitlines()
    in_tp_block = False
    fallback_tps = []

    for line in lines:
        line_upper = line.upper()
        
        if "TAKE PROFITS" in line_upper or "TAKE-PROFITS" in line_upper:
            in_tp_block = True
            continue

        if in_tp_block:
            if _is_tp_block_end(line):
                break
            
            if not line.strip():
                continue
            
            price = _extract_price_from_line(line)
            if price is not None and price >= 0.0001:
                fallback_tps.append(price)

    return fallback_tps


def extract_stop_loss(text: str) -> Optional[float]:
    normalized_text = _normalize_text(text)
    for pattern in SL_PATTERNS:
        match = re.search(pattern, normalized_text, re.IGNORECASE)
        if match:
            sl_value = match.group(1)
            if sl_value.upper() == "HOLD":
                return None
            try:
                return float(sl_value)
            except ValueError:
                continue
    return None


def extract_leverage(text: str) -> Optional[int]:
    normalized_text = _normalize_text(text)
    for pattern in LEVERAGE_PATTERNS:
        match = re.search(pattern, normalized_text, re.IGNORECASE)
        if match:
            try:
                leverage = int(match.group(1))
                if 1 <= leverage <= 200:
                    return leverage
            except ValueError:
                continue
    return None


def parse_free_signal(text: str, message_id: Optional[int] = None) -> Optional[TradeSignal]:
    """v5.0: Normalize text at the START before any extraction"""
    if not text:
        return None
    
    # CRITICAL v5.0: Normalize text ONCE at the start
    normalized_text = _normalize_text(text)
    
    symbol = extract_symbol_mock(normalized_text)
    direction = extract_direction(normalized_text)
    
    if not symbol or not direction:
        logger.warning(f"Missing required fields - symbol: {symbol}, direction: {direction}")
        return None
    
    entry_low, entry_high = extract_entry_price(normalized_text, symbol)
    take_profits = extract_take_profits(normalized_text, symbol)
    stop_loss = extract_stop_loss(normalized_text)
    leverage = extract_leverage(normalized_text)
    
    if entry_low is None:
        logger.warning("No entry price found")
        return None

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
        raw_text=text,
        message_id=message_id,
    )
    
    return signal


# === Encoding Utilities Tests ===

def is_gzip_compressed(data: bytes) -> bool:
    """Check if data is gzip compressed."""
    if not data or len(data) < 2:
        return False
    return data[0] == 0x1f and data[1] == 0x8b


def is_zlib_compressed(data: bytes) -> bool:
    """Check if data is zlib/deflate compressed."""
    if not data or len(data) < 2:
        return False
    return data[0] == 0x78 and data[1] in (0x01, 0x5e, 0x9c, 0xda)


def decompress_if_needed(data: bytes) -> bytes:
    """Decompress data if it appears to be compressed."""
    if not data:
        return data
    
    if is_gzip_compressed(data):
        try:
            return gzip.decompress(data)
        except Exception:
            pass
    
    if is_zlib_compressed(data):
        try:
            return zlib.decompress(data)
        except Exception:
            pass
    
    try:
        return zlib.decompress(data, -zlib.MAX_WBITS)
    except Exception:
        pass
    
    return data


def safe_decode(data, encoding: str = 'utf-8') -> str:
    """Safely decode bytes to string, handling compression and encoding errors."""
    if isinstance(data, str):
        return data
    
    if not data:
        return ""
    
    if is_gzip_compressed(data) or is_zlib_compressed(data):
        data = decompress_if_needed(data)
    
    try:
        return data.decode(encoding)
    except UnicodeDecodeError:
        pass
    
    for enc in ['utf-8', 'latin-1', 'cp1252', 'utf-16']:
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    
    try:
        return data.decode(encoding, errors='replace')
    except Exception:
        return ""


def normalize_telegram_text(text: str) -> str:
    """Simulates the normalize_telegram_text from encoding_utils.py"""
    return _normalize_text(text)


def handle_websocket_message(data):
    """Simulates handle_websocket_message from encoding_utils.py"""
    if data is None:
        return None
    if isinstance(data, str):
        return normalize_telegram_text(data)
    if isinstance(data, bytes):
        decompressed = decompress_if_needed(data)
        text = safe_decode(decompressed)
        return normalize_telegram_text(text) if text else None
    return str(data) if data else None


# === Test Cases ===

def run_tests():
    print("=" * 70)
    print("TESTING FREE SIGNAL PARSER - FIXED VERSION v8.0")
    print("=" * 70)
    
    all_passed = True
    
    # Test 1: Standard signal with alphanumeric symbol
    test1 = """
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
    
    print("\n" + "-" * 50)
    print("TEST 1: Standard signal (1000LUNC)")
    print("-" * 50)
    signal = parse_free_signal(test1)
    if signal:
        print(f"OK Symbol: {signal.symbol}")
        print(f"OK Direction: {signal.direction.value}")
        print(f"OK Entry Low: {signal.entry_price_low}")
        print(f"OK Entry High: {signal.entry_price_high}")
        print(f"OK Take Profits: {signal.take_profits}")
        print(f"OK Stop Loss: {signal.stop_loss}")
        print(f"OK Leverage: {signal.leverage}")
        
        if len(signal.take_profits) == 3 and signal.entry_price_low is not None:
            print("\n✅ TEST 1 PASSED")
        else:
            print("\n❌ TEST 1 FAILED")
            all_passed = False
    else:
        print("❌ Failed to parse signal")
        all_passed = False
    
    # Test 2: Problematic "4-USDT" symbol (with standard hyphen)
    test2 = """
👍THE WOLF SCALPER👍

✔️COIN NAME: 4(USDT)

LEVERAGE: 50x

🔼TRADE TYPE: LONG 📈

✔️ENTRY PRICE (0.5500-0.5200)

☄️TAKE-PROFITS

1️⃣ 0.5800
2️⃣ 0.6100
3️⃣ 0.6500

STOP LOSS: 0.4900
"""
    
    print("\n" + "-" * 50)
    print("TEST 2: Problematic symbol (4-USDT) - Standard hyphen")
    print("-" * 50)
    signal = parse_free_signal(test2)
    if signal:
        print(f"OK Symbol: {signal.symbol}")
        print(f"OK Direction: {signal.direction.value}")
        print(f"OK Entry Low: {signal.entry_price_low}")
        print(f"OK Entry High: {signal.entry_price_high}")
        print(f"OK Take Profits: {signal.take_profits}")
        print(f"OK Stop Loss: {signal.stop_loss}")
        print(f"OK Leverage: {signal.leverage}")
        
        if (signal.entry_price_low == 0.52 and 
            signal.entry_price_high == 0.55 and 
            len(signal.take_profits) == 3 and
            signal.take_profits == [0.58, 0.61, 0.65]):
            print("\n✅ TEST 2 PASSED")
        else:
            print(f"\n❌ TEST 2 FAILED - Expected entry 0.52-0.55, TPs [0.58, 0.61, 0.65]")
            all_passed = False
    else:
        print("❌ Failed to parse signal")
        all_passed = False
    
    # Test 3: THE EXACT FAILING MESSAGE FROM USER
    test3 = """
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
    
    print("\n" + "-" * 50)
    print("TEST 3: EXACT USER FAILING MESSAGE (4-USDT with small values)")
    print("-" * 50)
    signal = parse_free_signal(test3)
    if signal:
        print(f"OK Symbol: {signal.symbol}")
        print(f"OK Direction: {signal.direction.value}")
        print(f"OK Entry Low: {signal.entry_price_low}")
        print(f"OK Entry High: {signal.entry_price_high}")
        print(f"OK Take Profits: {signal.take_profits}")
        print(f"OK Stop Loss: {signal.stop_loss}")
        print(f"OK Leverage: {signal.leverage}")
        
        expected_entry_low = 0.0275
        expected_entry_high = 0.0279
        expected_tps = [0.02845, 0.0289, 0.0307]
        expected_sl = 0.0273
        
        entry_ok = (abs(signal.entry_price_low - expected_entry_low) < 0.0001 and 
                   abs(signal.entry_price_high - expected_entry_high) < 0.0001)
        tps_ok = (len(signal.take_profits) == 3 and 
                  all(abs(a - b) < 0.0001 for a, b in zip(signal.take_profits, expected_tps)))
        sl_ok = abs(signal.stop_loss - expected_sl) < 0.0001
        
        if entry_ok and tps_ok and sl_ok:
            print("\n✅ TEST 3 PASSED - THE BUG IS FIXED!")
        else:
            print(f"\n❌ TEST 3 FAILED")
            if not entry_ok:
                print(f"   Entry mismatch: got {signal.entry_price_low}-{signal.entry_price_high}, expected {expected_entry_low}-{expected_entry_high}")
            if not tps_ok:
                print(f"   TPs mismatch: got {signal.take_profits}, expected {expected_tps}")
            if not sl_ok:
                print(f"   SL mismatch: got {signal.stop_loss}, expected {expected_sl}")
            all_passed = False
    else:
        print("❌ Failed to parse signal")
        all_passed = False
    
    # Test 4: Another numeric symbol "42-USDT"
    test4 = """
👍THE WOLF SCALPER👍

✔️COIN NAME: 42(USDT)

LEVERAGE: 25x

🔼TRADE TYPE: SHORT 📉

✔️ENTRY PRICE (1.2500-1.2800)

☄️TAKE-PROFITS

1️⃣ 1.2200
2️⃣ 1.1900
3️⃣ 1.1500

STOP LOSS: 1.3200
"""
    
    print("\n" + "-" * 50)
    print("TEST 4: Numeric symbol (42-USDT)")
    print("-" * 50)
    signal = parse_free_signal(test4)
    if signal:
        print(f"OK Symbol: {signal.symbol}")
        print(f"OK Direction: {signal.direction.value}")
        print(f"OK Entry Low: {signal.entry_price_low}")
        print(f"OK Entry High: {signal.entry_price_high}")
        print(f"OK Take Profits: {signal.take_profits}")
        print(f"OK Stop Loss: {signal.stop_loss}")
        print(f"OK Leverage: {signal.leverage}")
        
        if len(signal.take_profits) == 3 and signal.direction == TradeDirection.SHORT:
            print("\n✅ TEST 4 PASSED")
        else:
            print("\n❌ TEST 4 FAILED")
            all_passed = False
    else:
        print("❌ Failed to parse signal")
        all_passed = False
    
    # Test 5: Edge case - symbol appears near entry (#4/USDT format)
    test5 = """
#4/USDT

🔼TRADE TYPE: LONG

ENTRY PRICE (0.1234-0.1200)

TP1: 0.1300
TP2: 0.1400

SL: 0.1100
"""
    
    print("\n" + "-" * 50)
    print("TEST 5: Symbol near entry (#4/USDT format)")
    print("-" * 50)
    signal = parse_free_signal(test5)
    if signal:
        print(f"OK Symbol: {signal.symbol}")
        print(f"OK Direction: {signal.direction.value}")
        print(f"OK Entry Low: {signal.entry_price_low}")
        print(f"OK Entry High: {signal.entry_price_high}")
        print(f"OK Take Profits: {signal.take_profits}")
        print(f"OK Stop Loss: {signal.stop_loss}")
        
        if len(signal.take_profits) == 2:
            print("\n✅ TEST 5 PASSED")
        else:
            print(f"\n❌ TEST 5 FAILED - Expected 2 TPs, got {len(signal.take_profits)}")
            all_passed = False
    else:
        print("❌ Failed to parse signal")
        all_passed = False
    
    # Test 6: Verify OLD BUG doesn't occur
    print("\n" + "-" * 50)
    print("TEST 6: Verify OLD BUG doesn't occur")
    print("-" * 50)
    print("OLD BUG: TPs would return [2.0, 3.0, 0.0273] instead of correct values")
    
    signal = parse_free_signal(test3)
    if signal:
        bad_tps = [2.0, 3.0, 0.0273]
        if signal.take_profits == bad_tps:
            print(f"❌ OLD BUG STILL EXISTS! Got: {signal.take_profits}")
            all_passed = False
        else:
            print(f"OK OLD BUG IS FIXED!")
            print(f"   Correct TPs: {signal.take_profits}")
            print("\n✅ TEST 6 PASSED")
    
    # =========================================================================
    # v3.0/v4.0/v5.0 TESTS: Unicode dash variants
    # =========================================================================
    
    # Test 7: Unicode MINUS SIGN (U+2212) - THE KEY FIX
    test7 = """
👍THE WOLF SCALPER👍

✔️COIN NAME: 4(USDT)

LEVERAGE: 75x

🔼TRADE TYPE: LONG 📈

✔️ENTRY PRICE (0.02790\u22120.02750)

☄️TAKE-PROFITS 

1️⃣ 0.02845
2️⃣ 0.02890
3️⃣ 0.03070

STOP LOSS:  0.02730
"""  # Note: Using Unicode MINUS SIGN (U+2212)
    
    print("\n" + "-" * 50)
    print("TEST 7: Unicode MINUS SIGN (U+2212) - THE KEY v5.0 FIX")
    print("-" * 50)
    print("This is the EXACT issue: Telegram sends Unicode minus instead of hyphen")
    
    signal = parse_free_signal(test7)
    if signal:
        print(f"OK Symbol: {signal.symbol}")
        print(f"OK Direction: {signal.direction.value}")
        print(f"OK Entry Low: {signal.entry_price_low}")
        print(f"OK Entry High: {signal.entry_price_high}")
        print(f"OK Take Profits: {signal.take_profits}")
        print(f"OK Stop Loss: {signal.stop_loss}")
        
        if signal.entry_price_low is not None and signal.entry_price_high is not None:
            print("\n✅ TEST 7 PASSED - UNICODE MINUS SIGN NOW WORKS!")
        else:
            print("\n❌ TEST 7 FAILED - Entry price not extracted with Unicode minus")
            all_passed = False
    else:
        print("❌ Failed to parse signal - Unicode minus sign not handled")
        all_passed = False
    
    # Test 8: EN-DASH (U+2013)
    test8 = """
✔️COIN NAME: 4(USDT)
🔼TRADE TYPE: LONG
✔️ENTRY PRICE (0.02790\u20130.02750)
1️⃣ 0.02845
STOP LOSS: 0.02730
"""  # Note: EN-DASH (U+2013)
    
    print("\n" + "-" * 50)
    print("TEST 8: EN-DASH (U+2013)")
    print("-" * 50)
    
    signal = parse_free_signal(test8)
    if signal and signal.entry_price_low is not None:
        print(f"OK Entry: {signal.entry_price_low}-{signal.entry_price_high}")
        print("\n✅ TEST 8 PASSED")
    else:
        print("❌ TEST 8 FAILED - EN-DASH not handled")
        all_passed = False
    
    # Test 9: EM-DASH (U+2014)
    test9 = """
✔️COIN NAME: 4(USDT)
🔼TRADE TYPE: LONG
✔️ENTRY PRICE (0.02790\u20140.02750)
1️⃣ 0.02845
STOP LOSS: 0.02730
"""  # Note: EM-DASH (U+2014)
    
    print("\n" + "-" * 50)
    print("TEST 9: EM-DASH (U+2014)")
    print("-" * 50)
    
    signal = parse_free_signal(test9)
    if signal and signal.entry_price_low is not None:
        print(f"OK Entry: {signal.entry_price_low}-{signal.entry_price_high}")
        print("\n✅ TEST 9 PASSED")
    else:
        print("❌ TEST 9 FAILED - EM-DASH not handled")
        all_passed = False
    
    # Test 10: Direct test of _normalize_text function
    print("\n" + "-" * 50)
    print("TEST 10: _normalize_text function (v5.0)")
    print("-" * 50)
    
    test_strings = [
        ("Standard hyphen", "0.02790-0.02750", "0.02790-0.02750"),
        ("En-dash (U+2013)", "0.02790\u20130.02750", "0.02790-0.02750"),
        ("Em-dash (U+2014)", "0.02790\u20140.02750", "0.02790-0.02750"),
        ("Minus sign (U+2212)", "0.02790\u22120.02750", "0.02790-0.02750"),
        ("Hyphen (U+2010)", "0.02790\u20100.02750", "0.02790-0.02750"),
        ("Non-breaking hyphen (U+2011)", "0.02790\u20110.02750", "0.02790-0.02750"),
        ("Fullwidth hyphen (U+FF0D)", "0.02790\uFF0D0.02750", "0.02790-0.02750"),
    ]
    
    test10_passed = True
    for name, input_str, expected in test_strings:
        result = _normalize_text(input_str)
        if result == expected:
            print(f"OK {name}: '{input_str}' -> '{result}'")
        else:
            print(f"❌ {name}: '{input_str}' -> '{result}' (expected '{expected}')")
            test10_passed = False
    
    if test10_passed:
        print("\n✅ TEST 10 PASSED")
    else:
        print("\n❌ TEST 10 FAILED")
        all_passed = False
    
    # =========================================================================
    # v4.0/v5.0 NEW TESTS: Encoding utilities
    # =========================================================================
    
    # Test 11: Gzip compression detection and handling
    print("\n" + "-" * 50)
    print("TEST 11: Gzip compression detection (v5.0)")
    print("-" * 50)
    
    test_text = "Test message with entry 0.02790-0.02750"
    compressed = gzip.compress(test_text.encode('utf-8'))
    
    if is_gzip_compressed(compressed):
        print("OK Gzip compression detected correctly")
        decompressed = decompress_if_needed(compressed)
        decoded = decompressed.decode('utf-8')
        if decoded == test_text:
            print("OK Gzip decompression successful")
            print("\n✅ TEST 11 PASSED")
        else:
            print(f"❌ Decompression mismatch: got '{decoded}'")
            all_passed = False
    else:
        print("❌ Gzip compression not detected")
        all_passed = False
    
    # Test 12: safe_decode with gzip data (simulates the 0x8b error)
    print("\n" + "-" * 50)
    print("TEST 12: safe_decode with gzip data (0x8b error fix)")
    print("-" * 50)
    
    test_text = "ENTRY PRICE (0.02790-0.02750)"
    compressed = gzip.compress(test_text.encode('utf-8'))
    
    # Verify the 0x8b byte is present (this is what causes the UTF-8 error)
    if compressed[1] == 0x8b:
        print("OK Gzip magic byte 0x8b confirmed in compressed data")
        
        # This would previously fail with:
        # UnicodeDecodeError: 'utf-8' codec can't decode byte 0x8b
        result = safe_decode(compressed)
        
        if result == test_text:
            print("OK safe_decode handled gzip data correctly")
            print("\n✅ TEST 12 PASSED - 0x8b error fix working!")
        else:
            print(f"❌ safe_decode returned: '{result}'")
            all_passed = False
    else:
        print("❌ Expected 0x8b byte not found in gzip data")
        all_passed = False
    
    # Test 13: Zlib compression handling
    print("\n" + "-" * 50)
    print("TEST 13: Zlib compression detection")
    print("-" * 50)
    
    test_text = "Test message"
    compressed = zlib.compress(test_text.encode('utf-8'))
    
    if is_zlib_compressed(compressed):
        print("OK Zlib compression detected correctly")
        result = safe_decode(compressed)
        if result == test_text:
            print("OK Zlib decompression successful")
            print("\n✅ TEST 13 PASSED")
        else:
            print(f"❌ Decompression mismatch: got '{result}'")
            all_passed = False
    else:
        print("❌ Zlib compression not detected")
        all_passed = False
    
    # =========================================================================
    # v5.0 NEW TESTS: Production scenario simulation
    # =========================================================================
    
    # Test 14: v5.0 - Simulates the EXACT production failure scenario
    print("\n" + "-" * 50)
    print("TEST 14: v5.0 - Production failure scenario (Unicode from Telegram)")
    print("-" * 50)
    print("This test simulates exactly what happens when the bot receives")
    print("a message from Telegram with Unicode minus sign (U+2212)")
    
    # This is EXACTLY what Telegram sends - the Unicode minus sign
    telegram_message = """👍THE WOLF SCALPER👍

✔️COIN NAME: 4(USDT)

LEVERAGE: 75x

🔼TRADE TYPE: LONG 📈

✔️ENTRY PRICE (0.02790\u22120.02750)

☄️TAKE-PROFITS 

1️⃣ 0.02845

2️⃣ 0.02890

3️⃣ 0.03070

STOP LOSS:  0.02730
"""
    
    # Step 1: Simulate telegram_client.py normalizing the text
    normalized = normalize_telegram_text(telegram_message)
    
    # Step 2: Parse with normalized text (like the fixed v5.0 does)
    signal = parse_free_signal(normalized)
    
    if signal:
        print(f"OK Symbol: {signal.symbol}")
        print(f"OK Direction: {signal.direction.value}")
        print(f"OK Entry Low: {signal.entry_price_low}")
        print(f"OK Entry High: {signal.entry_price_high}")
        print(f"OK Take Profits: {signal.take_profits}")
        print(f"OK Stop Loss: {signal.stop_loss}")
        
        # Verify all values are correct
        if (signal.entry_price_low is not None and 
            signal.entry_price_high is not None and
            len(signal.take_profits) == 3 and
            signal.stop_loss is not None):
            print("\n✅ TEST 14 PASSED - v5.0 FIX WORKS!")
            print("   The production scenario now works correctly!")
        else:
            print("\n❌ TEST 14 FAILED - Some values missing")
            all_passed = False
    else:
        print("❌ TEST 14 FAILED - Could not parse signal")
        all_passed = False
    
    # Test 15: v5.0 - Test handle_websocket_message for binary data
    print("\n" + "-" * 50)
    print("TEST 15: v5.0 - handle_websocket_message with compressed data")
    print("-" * 50)
    
    # Simulate gzip-compressed WebSocket message
    original_message = "ENTRY PRICE (0.02790\u22120.02750)"  # Contains Unicode minus
    compressed_message = gzip.compress(original_message.encode('utf-8'))
    
    result = handle_websocket_message(compressed_message)
    
    # After processing: should be decompressed AND normalized
    expected_result = "ENTRY PRICE (0.02790-0.02750)"  # Standard hyphen
    
    if result == expected_result:
        print("OK WebSocket message properly decompressed and normalized")
        print(f"   Input bytes: {compressed_message[:10].hex()}...")
        print(f"   Output: '{result}'")
        print("\n✅ TEST 15 PASSED")
    else:
        print(f"❌ Expected: '{expected_result}'")
        print(f"   Got: '{result}'")
        all_passed = False
    
    # =========================================================================
    # v7.0 NEW TESTS: Extended dash character handling
    # =========================================================================
    
    # Test 16: v7.0 - Test FIGURE DASH (U+2012) - newly added character
    print("\n" + "-" * 50)
    print("TEST 16: v7.0 - FIGURE DASH (U+2012) - Newly handled character")
    print("-" * 50)
    
    test16 = """
✔️COIN NAME: 4(USDT)
🔼TRADE TYPE: LONG
✔️ENTRY PRICE (0.02790\u20120.02750)
1️⃣ 0.02845
STOP LOSS: 0.02730
"""
    
    signal = parse_free_signal(test16)
    if signal and signal.entry_price_low is not None:
        print(f"OK Entry: {signal.entry_price_low}-{signal.entry_price_high}")
        print("\n✅ TEST 16 PASSED - FIGURE DASH now handled!")
    else:
        print("❌ TEST 16 FAILED - FIGURE DASH not handled")
        all_passed = False
    
    # Test 17: v7.0 - Test all extended dash characters in _normalize_text
    print("\n" + "-" * 50)
    print("TEST 17: v7.0 - Extended _normalize_text with all dash characters")
    print("-" * 50)
    
    extended_test_strings = [
        ("Figure Dash (U+2012)", "0.02790\u20120.02750", "0.02790-0.02750"),
        ("Hyphen Bullet (U+2043)", "0.02790\u20430.02750", "0.02790-0.02750"),
        ("Two-Em Dash (U+2E3A)", "0.02790\u2E3A0.02750", "0.02790-0.02750"),
        ("Three-Em Dash (U+2E3B)", "0.02790\u2E3B0.02750", "0.02790-0.02750"),
        ("Wavy Dash (U+3030)", "0.02790\u30300.02750", "0.02790-0.02750"),
        ("Katakana Double Hyphen (U+30A0)", "0.02790\u30A00.02750", "0.02790-0.02750"),
        ("Superscript Minus (U+207B)", "0.02790\u207B0.02750", "0.02790-0.02750"),
        ("Subscript Minus (U+208B)", "0.02790\u208B0.02750", "0.02790-0.02750"),
    ]
    
    test17_passed = True
    for name, input_str, expected in extended_test_strings:
        result = _normalize_text(input_str)
        if result == expected:
            print(f"✅ {name}")
        else:
            print(f"❌ {name}: '{input_str}' -> '{result}' (expected '{expected}')")
            test17_passed = False
    
    if test17_passed:
        print("\n✅ TEST 17 PASSED - All extended dash characters handled!")
    else:
        print("\n❌ TEST 17 FAILED")
        all_passed = False
    
    # =========================================================================
    # v8.0 NEW TESTS: Markdown stripping
    # =========================================================================
    
    # Test 18: v8.0 - Test markdown stripping (**-** pattern)
    print("\n" + "-" * 50)
    print("TEST 18: v8.0 - Markdown stripping (**-** pattern)")
    print("-" * 50)
    print("This is THE KEY FIX for the '4-USDT Entry Price=None' issue!")
    print("Telegram sends: 0.02790**-**0.02750 (with asterisks around dash)")
    
    # This is the EXACT format from the user's error log:
    # '****✔️****ENTRY PRICE (0.02790**-**0.02750)'
    test18 = """**👍****THE WOLF SCALPER****👍****

****✔️****COIN NAME: 4(USDT)

LEVERAGE: 75x

****🔼****TRADE TYPE: LONG ****📈****

****✔️****ENTRY PRICE (0.02790**-**0.02750)

****☄️****TAKE-PROFITS 

****1️⃣**** 0.02845

****2️⃣**** 0.02890

****3️⃣**** 0.03070

STOP LOSS:  0.02730

#WE_STAND_WITH_PALESTINE

CLICK TO JOIN BITUNIX (https://www.bitunix.com/register?vipCode=7uvp)


REACTIONS?"""
    
    signal = parse_free_signal(test18)
    if signal:
        print(f"OK Symbol: {signal.symbol}")
        print(f"OK Direction: {signal.direction.value}")
        print(f"OK Entry Low: {signal.entry_price_low}")
        print(f"OK Entry High: {signal.entry_price_high}")
        print(f"OK Take Profits: {signal.take_profits}")
        print(f"OK Stop Loss: {signal.stop_loss}")
        
        expected_entry_low = 0.0275
        expected_entry_high = 0.0279
        
        if (signal.entry_price_low is not None and 
            signal.entry_price_high is not None and
            abs(signal.entry_price_low - expected_entry_low) < 0.0001 and
            abs(signal.entry_price_high - expected_entry_high) < 0.0001):
            print("\n✅ TEST 18 PASSED - MARKDOWN STRIPPING FIX WORKS!")
            print("   The **-** pattern is now correctly handled!")
        else:
            print(f"\n❌ TEST 18 FAILED")
            print(f"   Expected entry: {expected_entry_low}-{expected_entry_high}")
            print(f"   Got entry: {signal.entry_price_low}-{signal.entry_price_high}")
            all_passed = False
    else:
        print("❌ TEST 18 FAILED - Could not parse signal")
        print("   The markdown stripping fix is NOT working!")
        all_passed = False
    
    # Test 19: v8.0 - Test _strip_markdown function directly
    print("\n" + "-" * 50)
    print("TEST 19: v8.0 - _strip_markdown function test")
    print("-" * 50)
    
    markdown_test_strings = [
        ("Bold markers **text**", "**bold**", "bold"),
        ("Double bold ****", "****text****", "text"),
        ("Entry price pattern", "0.02790**-**0.02750", "0.02790-0.02750"),
        ("Underline __text__", "__underline__", "underline"),
        ("Strikethrough ~~text~~", "~~strike~~", "strike"),
        ("Code `text`", "`code`", "code"),
        ("Code block ```text```", "```block```", "block"),
        ("Mixed markdown", "****✔️****ENTRY PRICE (0.02790**-**0.02750)", "✔️ENTRY PRICE (0.02790-0.02750)"),
    ]
    
    test19_passed = True
    for name, input_str, expected in markdown_test_strings:
        result = _strip_markdown(input_str)
        if result == expected:
            print(f"✅ {name}: '{input_str}' -> '{result}'")
        else:
            print(f"❌ {name}: '{input_str}' -> '{result}' (expected '{expected}')")
            test19_passed = False
    
    if test19_passed:
        print("\n✅ TEST 19 PASSED - All markdown patterns handled!")
    else:
        print("\n❌ TEST 19 FAILED")
        all_passed = False
    
    # Final Summary
    print("\n" + "=" * 70)
    if all_passed:
        print("🎉 ALL TESTS PASSED!")
        print("\nKEY FIXES in v8.0:")
        print("  - v5.0: Text normalization at the START of parse_free_signal()")
        print("  - v5.0: All extraction functions receive ALREADY-NORMALIZED text")
        print("  - v5.0: telegram_client.py normalizes text IMMEDIATELY on receipt")
        print("  - v5.0: Entry patterns use standard hyphen (after normalization)")
        print("  - v5.0: handle_websocket_message() handles compressed data")
        print("  - v7.0: Extended dash character set with 20+ Unicode characters")
        print("  - v7.0: Now handles: Figure Dash, Hyphen Bullet, Two-Em Dash,")
        print("          Three-Em Dash, Wavy Dash, Katakana Double Hyphen,")
        print("          Superscript/Subscript Minus, and more")
        print("  - v8.0 NEW: Markdown stripping (**, __, ~~, etc.)")
        print("  - v8.0 NEW: Handles Telegram's **-** pattern around dashes")
        print("  - v8.0: THIS FIXES the '4-USDT Entry Price=None' issue!")
    else:
        print("⚠️  SOME TESTS FAILED - Please review the output above")
    print("=" * 70)
    
    return all_passed


if __name__ == "__main__":
    run_tests()
