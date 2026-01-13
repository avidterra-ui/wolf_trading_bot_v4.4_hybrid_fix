# Wolf Trading Bot - Fix Progress v8.0

## Date: 2026-01-08

## Issue Fixed in v8.0

### Issue: Entry Price Not Extracted Due to Telegram Markdown Formatting
**Status**: **FIXED** (COMPREHENSIVE)

**Problem**:
- Entry price extraction STILL failed for "4-USDT" symbol even after v7.0 fixes
- The error log showed: `Entry low: None, Entry high: None`
- Despite extensive Unicode dash handling (20+ characters), entry extraction failed

**Error Log from User**:
```
[PARSE] Raw text preview: '**👍****THE WOLF SCALPER****👍****\n\n****✔️****COIN NAME: 4(USDT)\n\nLEVERAGE: 75x\n\n****🔼****TRADE TYPE: LONG ****📈****\n\n****✔️****ENTRY PRICE (0.02790**-**0.02750)\n\n...'
[PARSE] Entry low: None, Entry high: None
[PARSE_FAIL] Entry line found: '****✔️****ENTRY PRICE (0.02790**-**0.02750)'
```

**Root Cause Analysis**:

Looking at the entry line:
```
****✔️****ENTRY PRICE (0.02790**-**0.02750)
```

The dash between prices is wrapped in **markdown bold markers**:
- `0.02790` + `**-**` + `0.02750`
- The actual dash IS a standard hyphen (U+002D), but it's surrounded by `**`
- Our regex pattern `([0-9]+\.[0-9]+)\s*-\s*([0-9]+\.[0-9]+)` doesn't match!
- The pattern expects `0.02790-0.02750` but gets `0.02790**-**0.02750`

**Why v7.0 Didn't Fix This**:
- v7.0 focused on **Unicode dash characters** (en-dash, em-dash, minus sign, etc.)
- But this was NOT a Unicode dash issue - it's a **markdown formatting issue**
- Telegram sends raw markdown text with `**` around various elements
- The dash was already a standard hyphen, just wrapped in asterisks

**Solution (v8.0)**:
Added `_strip_markdown()` function to remove Telegram markdown formatting:

```python
def _strip_markdown(text: str) -> str:
    """Strip Telegram markdown formatting from text."""
    if not text:
        return text
    
    # Step 1: Remove **** (double bold/empty markers) FIRST
    text = text.replace('****', '')
    
    # Step 2: Remove ** (bold) - CRITICAL for **-** pattern
    text = text.replace('**', '')
    
    # Step 3: Remove __ (underline)
    text = text.replace('__', '')
    
    # Step 4: Remove ~~ (strikethrough)
    text = text.replace('~~', '')
    
    # Step 5: Remove ``` and ` (code)
    text = text.replace('```', '')
    text = text.replace('`', '')
    
    return text
```

**Result**:
```
Before: '0.02790**-**0.02750'
After:  '0.02790-0.02750'
```

Now the entry price regex matches correctly!

## Files Modified in v8.0

| File | Changes |
|------|---------|
| `src/free_signal_parser.py` | Added `_strip_markdown()` function; Updated `_normalize_text()` to call it FIRST |
| `src/utils/encoding_utils.py` | Added `strip_markdown()` function; Updated `normalize_telegram_text()` to call it FIRST |
| `test_parser_v8.py` | Added TEST 18 (markdown entry price) and TEST 19 (strip_markdown function test) |
| `FIX_PROGRESS_v8.0.md` | This document |

## Technical Details

### The Complete Normalization Flow (v8.0)

```
Raw Telegram Text
    ↓
Step 0: _strip_markdown()  ← NEW in v8.0
    - Removes ****, **, __, ~~, ```, `
    - Converts "0.02790**-**0.02750" to "0.02790-0.02750"
    ↓
Step 1: Unicode NFKC normalization
    ↓
Step 2: Unicode dash replacement (20+ variants → standard hyphen)
    ↓
Step 3: Whitespace normalization
    ↓
Step 4: Zero-width character removal
    ↓
Normalized Text (Ready for Regex Parsing)
```

### Markdown Patterns Handled

| Pattern | Description | Example |
|---------|-------------|---------|
| `****` | Empty bold/double markers | `****✔️****` → `✔️` |
| `**` | Bold markers | `**bold**` → `bold` |
| `__` | Underline markers | `__text__` → `text` |
| `~~` | Strikethrough markers | `~~strike~~` → `strike` |
| ``` ` ``` | Inline code | `` `code` `` → `code` |
| ``` ``` ``` | Code block | ` ```block``` ` → `block` |

### Why Order Matters

1. `****` must be removed BEFORE `**`
   - If we only remove `**`, `****` becomes empty, but the empty string doesn't interfere
   - Safer to explicitly handle `****` first

2. Markdown stripping must happen BEFORE Unicode normalization
   - Some markdown characters could be confused with Unicode characters
   - Clean the markdown first, then normalize

## Testing

### To verify the v8.0 fix:

1. **Run the test file:**
```bash
python test_parser_v8.py
```
All 19 tests should pass, including:
- TEST 18: v8.0 - Markdown stripping (**-** pattern)
- TEST 19: v8.0 - _strip_markdown function test

2. **Test with the EXACT failing message:**
```python
from src.free_signal_parser import parse_free_signal

# This is the EXACT format from the user's error log
signal_text = """**👍****THE WOLF SCALPER****👍****

****✔️****COIN NAME: 4(USDT)

LEVERAGE: 75x

****🔼****TRADE TYPE: LONG ****📈****

****✔️****ENTRY PRICE (0.02790**-**0.02750)

****☄️****TAKE-PROFITS 

****1️⃣**** 0.02845

****2️⃣**** 0.02890

****3️⃣**** 0.03070

STOP LOSS:  0.02730
"""

signal = parse_free_signal(signal_text)
print(f"Symbol: {signal.symbol}")  # Expected: 4USDT
print(f"Entry: {signal.entry_price_low} - {signal.entry_price_high}")  # Expected: 0.0275 - 0.0279
print(f"TPs: {signal.take_profits}")  # Expected: [0.02845, 0.0289, 0.0307]
```

## Version History

| Version | Date | Changes |
|---------|------|---------|
| v1.0 | - | Initial parser |
| v2.0 | - | Fixed TP extraction for numeric symbols |
| v3.0 | - | Added Unicode dash handling in regex patterns |
| v4.0 | - | Added text normalization and encoding utilities |
| v5.0 | - | Early normalization in parse_free_signal() |
| v6.0 | 2026-01-08 | Complete fix with encoding_utils.py and binary WS handling |
| v7.0 | 2026-01-08 | Extended to 20+ Unicode dash characters |
| **v8.0** | **2026-01-08** | **MARKDOWN STRIPPING: Handles Telegram's **-** pattern** |

## Key Learnings

1. **Different issues can produce the same symptom**: "Entry price = None" was caused by DIFFERENT issues:
   - v7.0 issue: Unicode dash characters
   - v8.0 issue: Markdown formatting around dashes

2. **Always examine the raw bytes/text**: The error log showed `**-**` pattern - looking at actual characters revealed the issue

3. **Telegram sends raw markdown**: Unlike some APIs that send parsed/rendered text, Telegram can send raw markdown formatting

4. **Order of operations matters**: Strip markdown FIRST, then normalize Unicode

5. **Test with REAL data**: Our unit tests used standard characters; real Telegram data had markdown formatting

## Summary

**The Issue**: Telegram sends markdown formatting `**-**` around dashes in entry prices.

**The Fix**: Added `_strip_markdown()` function to remove `**`, `__`, `~~`, ``` ` ``` before parsing.

**The Result**: Entry prices like `0.02790**-**0.02750` are now correctly parsed.

**All 19 tests pass, including the EXACT failing case from the user's error log.**
