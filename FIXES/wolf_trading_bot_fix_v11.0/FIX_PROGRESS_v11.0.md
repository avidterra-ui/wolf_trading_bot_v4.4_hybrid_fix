# Wolf Trading Bot - Fix Progress v11.0

**Release Date:** 2026-01-11  
**Baseline:** wolf_trading_bot_fix_v10.0.zip  
**Reference:** wolf_trading_bot_v4.4_hybrid_ws_rest

---

## Summary

Version 11.0 restores the authentication model from v4.4 and addresses all reported issues:

1. **Authentication** - .env-only authentication (no YAML fallback)
2. **Settings** - All 17 parameters properly exposed and saved
3. **GUI** - Lightweight pixel-style GUI suitable for old/low-spec hardware
4. **Dependencies** - Removed `rich` library for pure terminal GUI

---

## Critical Fixes

### 1. Authentication - .env ONLY

**Issue:** v10.0 had YAML config fallback for credentials  
**Fix:** Removed all YAML fallback, credentials loaded EXCLUSIVELY from `.env`

**Modified:** `src/utils/security.py`

```python
# v11.0: ALL credentials from .env ONLY (no YAML fallback)
class SecureConfigLoader:
    def load_config(self):
        return {
            'telegram': {
                'api_id': os.getenv('TELEGRAM_API_ID', ''),
                'api_hash': os.getenv('TELEGRAM_API_HASH', ''),
                ...
            },
            'bingx': {
                'api_key': os.getenv('BINGX_API_KEY', ''),
                'api_secret': os.getenv('BINGX_API_SECRET', ''),
                ...
            },
        }
```

**Required `.env` variables:**
- `TELEGRAM_API_ID`
- `TELEGRAM_API_HASH`
- `BINGX_API_KEY`
- `BINGX_API_SECRET`

### 2. All 17 Parameters Exposed

**Issue:** v10.0 startup menu only showed 10 parameters  
**Fix:** All 17 parameters from v4.4 + new parameters are now displayed and editable

**Parameters (17 total):**

**Original v4.4 (13):**
1. `leverage` - Trading leverage (1-200)
2. `position_size_usdt` - Margin per trade
3. `margin_mode` - CROSS only
4. `tp_percent` - Take profit %
5. `sl_percent` - Stop loss %
6. `trigger_offset` - TRIGGER_LIMIT trigger offset
7. `limit_offset` - TRIGGER_LIMIT limit offset
8. `price_tolerance_percent` - Max price deviation
9. `enable_vip_signals` - Trade VIP signals
10. `enable_free_signals` - Trade FREE signals
11. `free_tp_sl_mode` - from_signal/manual
12. `max_trades_per_day` - Daily trade limit
13. `dry_run` - Test mode (no real trades)

**Additional (4):**
14. `allow_opposite_direction_same_day` - Opposite dir same day
15. `max_same_direction_trades_per_day` - Same direction limit
16. `auto_trade_enabled` - AUTO/MANUAL mode (v9.0+)
17. `auto_trade_execution_delay_ms` - Delay before auto-trade (v9.0+)

**Modified:** `src/startup.py`, `src/models.py`

### 3. Lightweight Pixel GUI

**Issue:** GUI required `rich` library, not suitable for old hardware  
**Fix:** Pure terminal GUI using only ANSI escape codes

**Features:**
- Box drawing characters (ASCII compatible)
- ANSI color codes (works on all terminals)
- Animated loading spinner
- Dialog boxes for user interaction
- NUMBER-ONLY navigation
- Status display with exposure metrics
- Recent trade activity tracking

**Modified:** `src/pixel_gui.py`, `src/main.py`

**Removed dependency:** `rich>=13.0.0`

### 4. Models from_dict Fix

**Issue:** `BotSettings.from_dict()` was missing auto_trade parameters  
**Fix:** All 17 parameters now correctly mapped in `from_dict()`

**Modified:** `src/models.py`

```python
@classmethod
def from_dict(cls, data: dict) -> "BotSettings":
    return cls(
        # Original v4.4 parameters (13)
        leverage=data.get("leverage", 5),
        ...
        # Additional parameters (4)
        allow_opposite_direction_same_day=data.get("allow_opposite_direction_same_day", False),
        max_same_direction_trades_per_day=data.get("max_same_direction_trades_per_day", 1),
        # v9.0+ parameters
        auto_trade_enabled=data.get("auto_trade_enabled", False),
        auto_trade_execution_delay_ms=data.get("auto_trade_execution_delay_ms", 0),
    )
```

---

## Preserved Features (from v9.0/v10.0)

- **Entry price precision** - 0.02340 extracted as 0.0234 (not 0.02)
- **Futures sizing** - quantity = (margin × leverage) / price
- **Auto-trade execution** - TRIGGER_LIMIT orders when enabled
- **Hybrid fill detection** - WebSocket primary, REST fallback
- **WebSocket logging cleanup** - Animated spinner replaces spam

---

## Files Modified

| File | Changes |
|------|---------|
| `src/utils/security.py` | .env-only authentication |
| `src/models.py` | from_dict() with all 17 params |
| `src/startup.py` | All 17 params in menu |
| `src/pixel_gui.py` | Pure terminal GUI |
| `src/main.py` | Removed rich dependency |
| `requirements.txt` | Removed rich library |

---

## Installation

1. Extract `wolf_trading_bot_fix_v11.0.zip`
2. Create `.env` file with credentials:
   ```
   TELEGRAM_API_ID=your_id
   TELEGRAM_API_HASH=your_hash
   BINGX_API_KEY=your_key
   BINGX_API_SECRET=your_secret
   ```
3. Install dependencies: `pip install -r requirements.txt`
4. Run: `python -m src.main`

---

## Testing

```bash
# Run v9.0 tests
python test_v9_fixes.py

# Run parser tests
python test_parser_v8.py

# Test import
python -c "from src.main import WolfTradingBot; print('OK')"
```

---

## Backward Compatibility

- Settings files from v9.0/v10.0 are compatible
- New parameters have sensible defaults
- `.env` file format unchanged from v4.4

---

## Version History

| Version | Changes |
|---------|---------|
| v11.0 | .env-only auth, 17 params, pure terminal GUI |
| v10.0 | Missing files restored, GUI integrated |
| v9.0 | Entry price precision, futures sizing, auto-trade |
| v8.0 | Markdown stripping fix |
| v4.4 | Hybrid WS/REST fill detection |

---

**Made by Wolf Trading Bot**
