# Wolf Trading Bot v4.4 - HYBRID WEBSOCKET + REST FILL DETECTION

**Telegram -> BingX Auto-Trading System**

A production-ready Python bot that monitors THE WOLF (CRYPTO) Telegram channel for trading signals and automatically executes trades on BingX Futures using the TRIGGER_LIMIT execution model with hybrid WebSocket + REST fill detection.

---

## CRITICAL v4.4 Changes - Hybrid WebSocket + REST Fill Detection

This version extends the v4.3 TRIGGER_LIMIT execution model with a hybrid fill-detection workflow for faster and more reliable TP/SL placement.

### Why v4.4?

In v4.3, REST polling was the only method to detect when an entry order was filled. This had limitations:
- REST polling every 300ms added latency before TP/SL placement
- Network issues could delay fill detection
- No real-time updates

### Solution: Hybrid WebSocket + REST

v4.4 implements a dual-source fill detection system:

- **WebSocket (Primary)**: Real-time order updates for instant fill detection
- **REST (Fallback)**: Continues polling if WS disconnects or misses events
- **Shared State Machine**: Both sources update the same state; first wins
- **No Duplicate TP/SL**: State manager ensures TP/SL placed exactly once

### Non-Breaking Guarantees (Per Part 8)

- ✅ Keep existing TRIGGER_LIMIT logic
- ✅ Keep existing signature generation
- ✅ Keep existing price geometry
- ✅ Keep existing UX
- ✅ REST still works if WS fails
- ✅ Additive integration only

---

## v4.4 Architecture

### Part 1: Numeric Symbol Bug Fix (Mandatory)

Signals like `COIN NAME: 4(USDT)` now parse correctly:

- Accept formats: `4(USDT)`, `4USDT`, `4-USDT`, `BTCUSDT`
- Normalize: uppercase, remove parentheses, remove spaces
- Extract via boundary-delimited pattern: `[A-Z0-9]+-?USDT`
- Normalize to BingX format: `BTCUSDT` → `BTC-USDT`, `4USDT` → `4-USDT`
- Validate against cached contracts (apiStateOpen=true, status≠25)

### Part 2-8: Hybrid Fill Detection

| Component | Description |
|-----------|-------------|
| **WebSocket** | Primary feed for speed; listens for FILLED, CANCELED, REJECTED, EXPIRED |
| **REST Polling** | Fallback; continues if WS disconnects; stops when terminal state reached |
| **OrderStateManager** | Shared state: `{resolved: bool, status: str}`, first terminal event wins |
| **TP/SL Arming** | Unchanged logic; waits for FILLED; places TP/SL via TAKE_PROFIT_MARKET and STOP_MARKET |

### State Machine

```
Initial State: { resolved: false, status: null }

Events:
  - WS: ORDER_TRADE_UPDATE with status
  - REST: /openApi/swap/v2/trade/order query

Terminal States: FILLED, CANCELED, REJECTED, EXPIRED

Rules:
  - Both WS and REST can update state
  - First terminal event wins
  - Subsequent events ignored
  - TP/SL placed only once
```

---

## Features

### Signal Detection
- VIP Signals: Direction extracted from IMAGE via OCR
- FREE Signals: ALL data extracted from CAPTION TEXT via Regex
- First-Post Detection: Only trades the FIRST VIP signal (ignores replies)
- **Numeric Symbols Support**: 4-USDT, 1INCH-USDT, 1000PEPE-USDT all work

### Trading Execution (v4.4)
- **TRIGGER_LIMIT ONLY**: No LIMIT or MARKET orders for entry
- **Hybrid Fill Detection**: WS primary, REST fallback
- **TP/SL After Fill**: Placed ONLY after entry is FILLED (non-blocking)
- **No Duplicate TP/SL**: State manager ensures single placement
- **No Signature Mismatch**: Flat dict, sorted params, no mutation after signing
- **Symbol Validation**: MANDATORY via contracts endpoint

### UI/UX
- **NUMBER-ONLY Interface**: No free-text input allowed
- **Settings Persistence**: All settings stored in settings.json
- **Boot Flow**: Load → Display → 1) Continue 2) Modify 3) Reset

### Safety & Security
- Dry Run Mode: Test without real trades
- Price Tolerance: Skip trades if price deviates too much
- SL Hard Cap: Maximum 5% stop loss (without leverage)
- Minimal Permissions: Trading-only API access

---

## Quick Start

### Prerequisites

1. **Python 3.10+**: Download from [python.org](https://python.org)
2. **Tesseract OCR**: For VIP signal direction detection
3. **Telegram API**: Get credentials from [my.telegram.org](https://my.telegram.org)
4. **BingX API**: Create API key with **TRADING ONLY** permissions

### Installation

```bash
# Windows
install.bat

# Or manually:
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt

# Setup configuration
copy config\config.example.yaml config\config.yaml
copy .env.example .env

# Edit .env with your API keys
# Then authenticate Telegram
python -m src.main auth

# Run the bot
python -m src.main
```

---

## Configuration

### settings.json

Settings are stored in `settings.json` and persist across restarts:

```json
{
  "leverage": 5,
  "marginMode": "CROSS",
  "tpPercent": 10,
  "slPercent": 2,
  "triggerOffset": 0.0002,
  "limitOffset": 0.0005,
  "position_size_usdt": 1.0,
  "max_trades_per_day": 5,
  "price_tolerance_percent": 0.03,
  "dry_run": true
}
```

### Boot Flow

On startup:
1. Load settings.json if present
2. Display settings clearly
3. Prompt user:
   - 1) Continue with these settings
   - 2) Modify settings
   - 3) Reset to defaults

Input must be numeric only.

---

## Order Structure

### Entry Order (TRIGGER_LIMIT)

```python
{
    "symbol": symbol,
    "side": side,
    "positionSide": position_side,
    "type": "TRIGGER_LIMIT",
    "stopPrice": stop_price,
    "price": limit_price,
    "quantity": qty,
    "workingType": "MARK_PRICE",
    "timeInForce": "GTC"
}
```

NO extra fields. NO JSON-encoded sub-objects.

### TP/SL Orders (After Fill)

TP/SL are placed ONLY after entry is FILLED (detected via hybrid WS+REST):

**Take Profit:**
```python
{
  "symbol": symbol,
  "side": opposite_side,
  "positionSide": position_side,
  "type": "TAKE_PROFIT_MARKET",
  "stopPrice": tp_price,
  "closePosition": True,
  "workingType": "MARK_PRICE"
}
```

**Stop Loss:**
```python
{
  "symbol": symbol,
  "side": opposite_side,
  "positionSide": position_side,
  "type": "STOP_MARKET",
  "stopPrice": sl_price,
  "closePosition": True,
  "workingType": "MARK_PRICE"
}
```

---

## Hybrid Fill Detection Flow

```
1. Place TRIGGER_LIMIT entry order
2. Create OrderState in StateManager
3. Start REST polling (fallback) in background
4. WS listens for ORDER_TRADE_UPDATE events
5. First source to detect FILLED/CANCELED/etc wins
6. On FILLED:
   a. Mark state as resolved
   b. Check TP/SL not already placed (state.tp_sl_placed)
   c. Place TP and SL orders
7. REST polling stops when terminal state reached
```

---

## Symbol Validation

### Contracts Endpoint

```
GET /openApi/swap/v2/quote/contracts
```

A symbol is tradable ONLY IF:
- `apiStateOpen == true`
- `status != 25`

Maintain a cached set: VALID_SYMBOLS

Reject signals NOT in this set.

### Numeric Symbols (v4.4 Bug Fix)

Signals like `COIN NAME: 4(USDT)` now work:

1. Normalize signal text: uppercase, remove `()`, remove spaces
2. Extract via pattern: `[A-Z0-9]+-?USDT`
3. Normalize to BingX format: `4USDT` → `4-USDT`
4. Validate against cached contracts

Regex (case-insensitive): `[A-Z0-9]+-?USDT`

---

## Expected Behavior (v4.4)

After implementing v4.4:
- ✅ Numeric symbols parse correctly (4-USDT, 1INCH-USDT)
- ✅ Signals like `COIN NAME: 4(USDT)` trade normally
- ✅ Faster TP/SL placement via WebSocket
- ✅ No missed fills (REST fallback if WS fails)
- ✅ No duplicate TP/SL placements
- ✅ No regressions from v4.3
- ✅ REST still works if WS fails

---

## DO NOT

- Use LIMIT orders for entry
- Trust signal entry prices
- Inline TP/SL in entry order
- Modify params after signing
- Use letter-only symbol parsing
- Rewrite the bot
- Remove REST polling
- Change TRIGGER_LIMIT logic
- Add aggressive orders or new order types

---

## Project Structure

```
wolf-trading-bot/
├── src/
│   ├── __init__.py
│   ├── main.py                 # Entry point
│   ├── startup.py              # NUMBER-ONLY menu interface
│   ├── telegram_client.py      # Telegram monitoring
│   ├── message_classifier.py   # Message type detection
│   ├── free_signal_parser.py   # FREE signal Regex parsing
│   ├── image_analyzer.py       # OCR for VIP signals
│   ├── tolerance_checker.py    # Price tolerance
│   ├── tp_sl_calculator.py     # TP/SL calculations
│   ├── bingx_client.py         # BingX API (TRIGGER_LIMIT + hybrid detection)
│   ├── trade_executor.py       # Order management (v4.4 hybrid)
│   ├── ws_client.py            # WebSocket client (v4.4 NEW)
│   ├── order_state.py          # Shared state manager (v4.4 NEW)
│   ├── feedback.py             # Console output
│   ├── models.py               # Data classes + BotSettings
│   └── utils/
│       ├── logging_setup.py
│       ├── security.py
│       └── symbol_utils.py     # Numeric symbol support (v4.4 enhanced)
├── tests/
├── config/
│   └── config.example.yaml
├── settings.json               # Persistent settings
├── requirements.txt
├── install.bat
├── auth.bat
├── run_bot.bat
└── README.md
```

---

## New Files in v4.4

| File | Purpose |
|------|---------|
| `src/ws_client.py` | BingX WebSocket client for real-time order updates |
| `src/order_state.py` | Shared OrderStateManager for WS+REST coordination |

---

## Testing

```bash
# Run all tests
pytest tests/ -v

# Run specific test
pytest tests/test_trade_executor.py -v
```

---

## Risk Disclaimer

**Trading cryptocurrencies involves substantial risk of loss.** This bot is provided as-is with no guarantees. You are solely responsible for your trading decisions.

- Always start with **DRY RUN** mode
- Use small position sizes
- Monitor the bot regularly
- Never risk money you can't afford to lose

---

## Changelog

### v4.4 (Current) - HYBRID WEBSOCKET + REST FILL DETECTION
- Hybrid WebSocket + REST fill-detection workflow
- WS as primary feed for speed; REST polling as fallback
- Both feed the same state machine; first terminal event wins
- No duplicate TP/SL placements (OrderStateManager)
- Numeric symbol bug fix (COIN NAME: 4(USDT) now works)
- New files: ws_client.py, order_state.py
- Updated: bingx_client.py, trade_executor.py, symbol_utils.py
- Added: websockets>=12.0 dependency
- Non-breaking: keeps all v4.3 behavior intact

### v4.3 - TRIGGER_LIMIT EXECUTION MODEL
- TRIGGER_LIMIT orders ONLY for entry (NO LIMIT, NO MARKET)
- TP/SL placed ONLY AFTER entry is FILLED (non-blocking)
- wait_until_filled() with NO timeout - let BingX decide
- Safe price geometry: stopPrice/limitPrice calculated from MARK_PRICE
- Signature fix: flat dict, sorted params, no mutation after signing
- Symbol validation via VALID_SYMBOLS set (apiStateOpen=true, status!=25)
- Numeric symbols support (4-USDT, 1INCH-USDT, 1000PEPE-USDT)
- NUMBER-ONLY menu interface
- Settings persistence via settings.json
- Boot flow: Load -> Display -> 1) Continue 2) Modify 3) Reset

### v4.2
- BingX USDT-M Swap V2 Compliance
- Symbol format BASE-USDT with dash
- Mandatory symbol validation

### v4.1
- Signal source identification
- Separate TP/SL modes for VIP/FREE
- Max trades per day
- Strict no market orders

### v4.0
- Initial production release

---

## Acceptance Criteria (v4.4)

| ID | Requirement | Status |
|----|-------------|--------|
| T1 | Numeric symbols parse correctly (4(USDT), 4-USDT) | ✅ |
| T2 | Signals like COIN NAME: 4(USDT) trade normally | ✅ |
| T3 | WebSocket detects FILLED, CANCELED, REJECTED, EXPIRED | ✅ |
| T4 | REST polling continues as fallback | ✅ |
| T5 | Shared state machine (first terminal wins) | ✅ |
| T6 | TP/SL placed only once (no duplicates) | ✅ |
| T7 | Faster TP/SL via WebSocket | ✅ |
| T8 | No regressions from v4.3 | ✅ |
| T9 | REST works if WS fails | ✅ |
| T10 | Non-breaking integration | ✅ |

---

**Made by Wolf Trading Bot**
