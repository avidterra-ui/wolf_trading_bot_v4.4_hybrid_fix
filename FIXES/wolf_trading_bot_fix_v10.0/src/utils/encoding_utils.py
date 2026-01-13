"""
Encoding utilities for Wolf Trading Bot v8.0.
Handles text normalization, compression, and encoding issues.

CRITICAL v6.0 FIXES:
1. WebSocket binary data handling (0x8b gzip error)
2. Unicode dash/minus character normalization for Telegram messages
3. Comprehensive text normalization for consistent parsing

CRITICAL v8.0 FIXES:
4. Telegram markdown formatting stripping
   - Raw Telegram messages contain **bold** and *italic* markdown
   - Entry price "0.02790**-**0.02750" has asterisks around the dash
   - This broke regex patterns expecting "0.02790-0.02750"
   - Now stripping all markdown formatting during normalization

The 0x8b error occurs when:
- BingX WebSocket sends gzip-compressed binary data
- Code tries to decode it as UTF-8 directly
- 0x1f 0x8b are gzip magic bytes, not valid UTF-8

Solution:
- Check for compression before decoding
- Decompress if needed, then decode
- Apply text normalization for consistent parsing
- Strip markdown formatting before parsing
"""

import gzip
import zlib
import unicodedata
from typing import Union, Optional


# ============================================================================
# COMPRESSION DETECTION AND HANDLING
# ============================================================================

def is_gzip_compressed(data: bytes) -> bool:
    """
    Check if data is gzip compressed.
    
    Gzip files start with magic bytes: 0x1f 0x8b
    The 0x8b byte is what causes the UTF-8 decode error!
    """
    if not data or len(data) < 2:
        return False
    return data[0] == 0x1f and data[1] == 0x8b


def is_zlib_compressed(data: bytes) -> bool:
    """
    Check if data is zlib/deflate compressed.
    
    Zlib format starts with: 0x78 followed by 0x01, 0x5e, 0x9c, or 0xda
    """
    if not data or len(data) < 2:
        return False
    # Check for zlib header
    if data[0] == 0x78 and data[1] in (0x01, 0x5e, 0x9c, 0xda):
        return True
    return False


def decompress_if_needed(data: bytes) -> bytes:
    """
    Decompress data if it appears to be compressed.
    
    Tries gzip first, then zlib, then raw deflate.
    Returns original data if decompression fails.
    """
    if not data:
        return data
    
    # Try gzip
    if is_gzip_compressed(data):
        try:
            return gzip.decompress(data)
        except Exception:
            pass
    
    # Try zlib
    if is_zlib_compressed(data):
        try:
            return zlib.decompress(data)
        except Exception:
            pass
    
    # Try raw deflate (no header)
    try:
        return zlib.decompress(data, -zlib.MAX_WBITS)
    except Exception:
        pass
    
    return data


def safe_decode(data: Union[bytes, str], encoding: str = 'utf-8') -> str:
    """
    Safely decode bytes to string, handling compression and encoding errors.
    
    THIS IS THE KEY FUNCTION THAT FIXES THE 0x8b ERROR!
    
    Args:
        data: Bytes to decode, or string (passed through)
        encoding: Primary encoding to try (default: utf-8)
        
    Returns:
        Decoded string, or empty string on failure
    """
    if isinstance(data, str):
        return data
    
    if not data:
        return ""
    
    # CRITICAL: Check for compression BEFORE trying to decode
    if is_gzip_compressed(data) or is_zlib_compressed(data):
        data = decompress_if_needed(data)
    
    # Try primary encoding
    try:
        return data.decode(encoding)
    except UnicodeDecodeError:
        pass
    
    # Try fallback encodings
    for enc in ['utf-8', 'latin-1', 'cp1252', 'utf-16']:
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    
    # Last resort: decode with replacement characters
    try:
        return data.decode(encoding, errors='replace')
    except Exception:
        return ""


# ============================================================================
# TEXT NORMALIZATION
# ============================================================================

# ============================================================================
# MARKDOWN STRIPPING (v8.0)
# ============================================================================
# Telegram sends text with markdown formatting that can interfere with parsing:
# - **bold** -> bold
# - *italic* -> italic
# - __underline__ -> underline
# - ~~strikethrough~~ -> strikethrough
# 
# CRITICAL v8.0: The entry price "0.02790**-**0.02750" becomes "0.02790-0.02750"
# after stripping markdown, which then matches our regex patterns correctly.


def strip_markdown(text: str) -> str:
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
    
    # Step 3: Remove __ (underline)
    text = text.replace('__', '')
    
    # Step 4: Remove ~~ (strikethrough)
    text = text.replace('~~', '')
    
    # Step 5: Remove ``` (code block) and ` (inline code)
    text = text.replace('```', '')
    text = text.replace('`', '')
    
    return text


# Unicode dash characters that Telegram might use
# CRITICAL v7.0: Extended to include ALL known dash-like characters
UNICODE_DASHES = {
    # Common dashes (originally handled)
    '\u2013': '-',  # En Dash (–)
    '\u2014': '-',  # Em Dash (—)
    '\u2212': '-',  # Minus Sign (−) - Often used by Telegram!
    '\u2010': '-',  # Hyphen (‐)
    '\u2011': '-',  # Non-Breaking Hyphen (‑)
    '\u2015': '-',  # Horizontal Bar (―)
    '\uFE63': '-',  # Small Hyphen-Minus (﹣)
    '\uFF0D': '-',  # Fullwidth Hyphen-Minus (－)
    # Additional dash characters (v7.0 fix)
    '\u2012': '-',  # Figure Dash (‒) - IMPORTANT: commonly used!
    '\u2043': '-',  # Hyphen Bullet (⁃)
    '\u2E3A': '-',  # Two-Em Dash (⸺)
    '\u2E3B': '-',  # Three-Em Dash (⸻)
    '\u3030': '-',  # Wavy Dash (〰)
    '\u30A0': '-',  # Katakana-Hiragana Double Hyphen (゠)
    '\uFE31': '-',  # Presentation Form For Vertical Em Dash (︱)
    '\uFE32': '-',  # Presentation Form For Vertical En Dash (︲)
    '\uFE58': '-',  # Small Em Dash (﹘)
    '\u207B': '-',  # Superscript Minus (⁻)
    '\u208B': '-',  # Subscript Minus (₋)
}

# Unicode whitespace characters to normalize
UNICODE_WHITESPACE = {
    '\u00A0': ' ',  # Non-breaking space
    '\u2000': ' ',  # En Quad
    '\u2001': ' ',  # Em Quad
    '\u2002': ' ',  # En Space
    '\u2003': ' ',  # Em Space
    '\u2004': ' ',  # Three-Per-Em Space
    '\u2005': ' ',  # Four-Per-Em Space
    '\u2006': ' ',  # Six-Per-Em Space
    '\u2007': ' ',  # Figure Space
    '\u2008': ' ',  # Punctuation Space
    '\u2009': ' ',  # Thin Space
    '\u200A': ' ',  # Hair Space
    '\u202F': ' ',  # Narrow No-Break Space
    '\u205F': ' ',  # Medium Mathematical Space
    '\u3000': ' ',  # Ideographic Space
}

# Zero-width characters to remove
ZERO_WIDTH_CHARS = [
    '\u200B',  # Zero Width Space
    '\u200C',  # Zero Width Non-Joiner
    '\u200D',  # Zero Width Joiner
    '\uFEFF',  # Byte Order Mark (BOM)
]


def normalize_telegram_text(text: str) -> str:
    """
    Normalize text from Telegram messages.
    
    CRITICAL v6.0: This function MUST be called IMMEDIATELY when text is
    extracted from Telegram messages, BEFORE any parsing operations.
    
    CRITICAL v8.0: Now strips markdown formatting FIRST, which handles
    the "0.02790**-**0.02750" pattern that was breaking entry extraction.
    
    This handles:
    1. **v8.0** Markdown formatting stripping (**, __, ~~, etc.)
    2. Unicode dash variants -> standard hyphen (U+002D)
    3. Various whitespace characters -> standard space
    4. NFKC normalization for consistent character representation
    5. Removes zero-width characters that can interfere with parsing
    
    The key insight is that Telegram sends:
    - Unicode MINUS SIGN (U+2212) which looks identical to hyphen
    - Markdown formatting like **-** around dashes
    Both break regex patterns using '-'. This normalizes them all.
    
    Args:
        text: Raw text from Telegram
        
    Returns:
        Normalized text ready for parsing
    """
    if not text:
        return ""
    
    # Step 0 (v8.0): Strip markdown formatting FIRST
    # This is CRITICAL - converts "0.02790**-**0.02750" to "0.02790-0.02750"
    text = strip_markdown(text)
    
    # Step 1: Apply NFKC normalization
    # This normalizes many character variations to their canonical forms
    try:
        text = unicodedata.normalize('NFKC', text)
    except Exception:
        pass
    
    # Step 2: Replace all Unicode dash variants with standard hyphen
    # This is THE CRITICAL FIX for the entry price extraction issue!
    for unicode_dash, replacement in UNICODE_DASHES.items():
        text = text.replace(unicode_dash, replacement)
    
    # Step 3: Normalize whitespace characters
    for unicode_ws, replacement in UNICODE_WHITESPACE.items():
        text = text.replace(unicode_ws, replacement)
    
    # Step 4: Remove zero-width characters
    for zw_char in ZERO_WIDTH_CHARS:
        text = text.replace(zw_char, '')
    
    return text


def handle_websocket_message(data: Union[bytes, str, None]) -> Optional[str]:
    """
    Handle WebSocket message with proper decompression and normalization.
    
    THIS IS THE KEY FUNCTION FOR ws_client.py!
    
    This function:
    1. Handles None gracefully
    2. Decompresses if needed (fixes 0x8b error)
    3. Decodes to string
    4. Normalizes text for consistent parsing
    
    Args:
        data: Raw WebSocket message (bytes, string, or None)
        
    Returns:
        Normalized string ready for processing, or None
    """
    if data is None:
        return None
    
    if isinstance(data, str):
        return normalize_telegram_text(data)
    
    if isinstance(data, bytes):
        # CRITICAL: Handle gzip-compressed binary data
        # This fixes the 0x8b UTF-8 decode error!
        if is_gzip_compressed(data) or is_zlib_compressed(data):
            decompressed = decompress_if_needed(data)
            decoded = safe_decode(decompressed)
        else:
            decoded = safe_decode(data)
        
        return normalize_telegram_text(decoded) if decoded else None
    
    # Unknown type - try converting to string
    try:
        return str(data) if data else None
    except Exception:
        return None


# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================

def has_unicode_dashes(text: str) -> bool:
    """Check if text contains any Unicode dash variants."""
    return any(dash in text for dash in UNICODE_DASHES.keys())


def debug_text_encoding(text: str) -> str:
    """
    Create debug output showing character codes.
    Useful for diagnosing encoding issues.
    """
    if not text:
        return "Empty text"
    
    lines = []
    for i, char in enumerate(text[:100]):  # Limit to first 100 chars
        if char in UNICODE_DASHES:
            lines.append(f"  pos {i}: {repr(char)} (Unicode dash -> will be normalized to '-')")
        elif ord(char) > 127:
            lines.append(f"  pos {i}: {repr(char)} U+{ord(char):04X}")
    
    if not lines:
        return "No special characters found in first 100 chars"
    
    return "\n".join(lines)


__all__ = [
    # Compression handling
    'is_gzip_compressed',
    'is_zlib_compressed',
    'decompress_if_needed',
    'safe_decode',
    # Text normalization
    'strip_markdown',
    'normalize_telegram_text',
    'handle_websocket_message',
    # Utility
    'has_unicode_dashes',
    'debug_text_encoding',
    # Constants
    'UNICODE_DASHES',
]
