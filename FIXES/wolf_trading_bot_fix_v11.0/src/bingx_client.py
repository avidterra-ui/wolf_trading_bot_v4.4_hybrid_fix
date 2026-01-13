"""
Secure BingX API client for Wolf Trading Bot v4.4.
Implements trading-only operations with minimal permissions.
Fully compliant with BingX USD-M Perpetual Futures (Swap V2) API.

CRITICAL v4.4 REQUIREMENTS:
- ONLY TRIGGER_LIMIT ORDERS are permitted for entry
- NO LIMIT or MARKET orders for entry under any circumstances
- TP/SL placed ONLY AFTER entry is FILLED (non-blocking)
- Signature: flat dict, sorted params, no mutation after signing
- Symbol validation via contracts endpoint before ANY trade
- HYBRID WebSocket + REST fill detection (WS primary, REST fallback)

v4.4 ADDITIONS (Non-breaking per Part 8):
- Hybrid WebSocket + REST fill-detection workflow
- WS as primary feed for speed
- REST polling as fallback
- Both feed the same state machine (OrderStateManager)
- No duplicate TP/SL placements
"""

import hashlib
import hmac
import json
import time
import asyncio
from threading import Thread
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode

import aiohttp

from . import feedback
from .models import OrderStatus, TradeDirection
from .order_state import get_state_manager, TERMINAL_STATUSES, FILLED_STATUS
from .utils.logging_setup import get_logger

logger = get_logger(__name__)


class BingXError(Exception):
    """Base exception for BingX API errors."""
    pass


class InsufficientBalanceError(BingXError):
    """Not enough balance to place trade."""
    pass


class SymbolNotFoundError(BingXError):
    """Symbol not available on exchange or not tradeable."""
    pass


class SymbolValidationError(BingXError):
    """Symbol validation failed - not found in contracts list or not tradeable."""
    pass


class LeverageSetError(BingXError):
    """Failed to set leverage - must succeed before placing order."""
    pass


class OrderFailedError(BingXError):
    """Order placement failed."""
    pass


class SecureBingXClient:
    """
    Secure BingX API client with minimal permissions.

    Security measures:
    1. Only uses TRADING endpoints (not withdrawal)
    2. API key should have trading-only permissions
    3. Does NOT access account personal data
    4. All requests signed with HMAC-SHA256

    CRITICAL v4.4 TRADING POLICY:
    - Entry orders: TRIGGER_LIMIT ONLY (NO LIMIT, NO MARKET)
    - TP/SL: TAKE_PROFIT_MARKET and STOP_MARKET (placed AFTER fill)
    - Signature: Flat dict, no nested JSON, sorted params, no mutation
    - Symbol validation: MANDATORY before ANY trade
    - Fill detection: Hybrid WebSocket + REST (WS primary, REST fallback)
    """

    # STRICT: Order type is TRIGGER_LIMIT only for entry
    ORDER_TYPE = "TRIGGER_LIMIT"

    # Default offsets for TRIGGER_LIMIT price geometry (from prompt)
    DEFAULT_TRIGGER_OFFSET = 0.0002  # 0.02% for stopPrice
    DEFAULT_LIMIT_OFFSET = 0.0005    # 0.05% for limitPrice

    # REST polling interval for fill detection
    REST_POLL_INTERVAL = 0.3  # 300ms per prompt

    # Permitted endpoints (trading operations only)
    PERMITTED_ENDPOINTS = [
        "/openApi/swap/v2/trade/order",       # Place order
        "/openApi/swap/v2/trade/leverage",    # Set leverage
        "/openApi/swap/v2/trade/marginType",  # Set margin type
        "/openApi/swap/v2/trade/allOrders",   # Query orders
        "/openApi/swap/v2/quote/price",       # Get price
        "/openApi/swap/v2/quote/premiumIndex",  # Get mark price
        "/openApi/swap/v2/quote/contracts",   # Get contract info
        "/openApi/swap/v2/user/balance",      # Available balance
    ]

    BASE_URL = "https://open-api.bingx.com"

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        trigger_offset: float = DEFAULT_TRIGGER_OFFSET,
        limit_offset: float = DEFAULT_LIMIT_OFFSET,
    ):
        """
        Initialize BingX client.

        Args:
            api_key: BingX API key (trading permissions only)
            api_secret: BingX API secret
            trigger_offset: Offset for stopPrice (default 0.02%)
            limit_offset: Offset for limitPrice (default 0.05%)
        """
        # Validate API credentials
        if not api_key or not api_secret:
            raise ValueError("API key and secret are required")

        # Clean and validate API key format
        self.api_key = api_key.strip()
        self.api_secret = api_secret.strip()

        # Store offsets for TRIGGER_LIMIT price geometry
        self.trigger_offset = trigger_offset
        self.limit_offset = limit_offset

        # Log warnings for common issues (without exposing secrets)
        if len(self.api_key) < 10:
            logger.warning("API key seems too short, please verify it's correct")
        if len(self.api_secret) < 10:
            logger.warning("API secret seems too short, please verify it's correct")

        self._session: Optional[aiohttp.ClientSession] = None

        # Cache for contract info and valid symbols
        self._contracts: Dict[str, Dict] = {}
        self._contracts_initialized = False
        self._valid_symbols: set = set()  # VALID_SYMBOLS per prompt Section 7

        # State manager for hybrid fill detection
        self._state_manager = get_state_manager()

        # WebSocket client (initialized separately)
        self._ws_client = None

    async def _get_session(self) -> aiohttp.ClientSession:
        """Get or create aiohttp session."""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    async def close(self):
        """Close the HTTP session and WebSocket."""
        if self._session and not self._session.closed:
            await self._session.close()
        
        if self._ws_client:
            await self._ws_client.stop()

    def _sign_request(self, params: Dict[str, Any]) -> str:
        """
        Sign request parameters with HMAC-SHA256.

        CRITICAL SIGNATURE RULES (from prompt Section 5):
        1. Build ONE flat dict
        2. Remove None / empty values BEFORE signing
        3. Add timestamp
        4. Sort params alphabetically
        5. Sign EXACT query string with urlencode
        6. NEVER modify params after signing

        NO NESTED OBJECTS (TP/SL must NOT be in entry order)

        Returns:
            Query string with signature appended (ready for URL)
        """
        # STEP 1: Copy params to avoid mutation issues
        sign_params = dict(params)

        # STEP 2: Filter out None and empty string values BEFORE anything else
        sign_params = {k: v for k, v in sign_params.items() if v is not None and v != ""}

        # STEP 3: Add timestamp
        sign_params["timestamp"] = int(time.time() * 1000)

        # STEP 4: Sort ALL params alphabetically
        sign_params = dict(sorted(sign_params.items()))

        # STEP 5: Use urlencode for proper query string building
        query_string = urlencode(sign_params)

        # Debug logging
        logger.debug(f"[SIGN] Query string for signing: {query_string}")
        logger.debug(f"[SIGN] Params being signed: {list(sign_params.keys())}")

        # STEP 6: Create HMAC SHA256 signature (hexdigest, NOT base64!)
        signature = hmac.new(
            self.api_secret.encode("utf-8"),
            query_string.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        logger.debug(f"[SIGN] Generated signature: {signature[:16]}...{signature[-16:]}")

        # STEP 7: Build final query string with signature appended
        # CRITICAL: Do NOT modify sign_params after this point
        final_query = f"{query_string}&signature={signature}"

        return final_query

    async def _request(
        self,
        method: str,
        endpoint: str,
        params: Optional[Dict] = None,
        signed: bool = True,
    ) -> Dict[str, Any]:
        """
        Make API request following BingX USDT-M Swap V2 API specification.

        CRITICAL: Per BingX API documentation:
        - All signed requests send parameters via QUERY STRING (not JSON body)
        - Signature is computed from sorted params + timestamp using HMAC SHA256 hexdigest
        - API key is passed in X-BX-APIKEY header
        - Symbol format: Use BTC-USDT (WITH dash)

        Args:
            method: HTTP method (GET, POST, DELETE)
            endpoint: API endpoint
            params: Request parameters (for query string)
            signed: Whether to sign the request

        Returns:
            API response as dictionary
        """
        session = await self._get_session()
        params = params or {}

        headers = {
            "X-BX-APIKEY": self.api_key,
        }

        url = f"{self.BASE_URL}{endpoint}"

        # Log request entry for debugging
        logger.debug(f"[REQUEST] {method} {endpoint}")
        logger.debug(f"[REQUEST] params: {params}")

        # Build query string based on request type
        if signed:
            # Generate signed query string (no mutation after this)
            signed_query = self._sign_request(params)
            url = f"{url}?{signed_query}"
            logger.debug(f"[REQUEST] Signed URL: {url[:150]}...")
        elif params:
            # For unsigned requests, just urlencode params
            url = f"{url}?{urlencode(params)}"

        try:
            request_kwargs = {"method": method, "url": url, "headers": headers}

            # CRITICAL: For BingX signed requests, do NOT send JSON body
            # All parameters are in the query string

            async with session.request(**request_kwargs) as response:
                raw_text = await response.text()

                logger.debug(f"[RESPONSE] Status: {response.status}")
                logger.debug(f"[RESPONSE] Body (first 500 chars): {raw_text[:500]}")

                data = json.loads(raw_text)

                if response.status != 200:
                    logger.error(f"[API_ERROR] HTTP {response.status}: {data}")
                    raise BingXError(f"API error: {data.get('msg', 'Unknown error')}")

                if data.get("code") != 0:
                    error_msg = data.get("msg", "Unknown error")
                    error_code = data.get("code", "N/A")

                    logger.error(f"[API_ERROR] BingX code={error_code}: {error_msg}")
                    logger.error(f"[API_ERROR] Endpoint: {endpoint}")
                    logger.error(f"[API_ERROR] Method: {method}")

                    # Provide helpful error messages for common issues
                    if "insufficient" in error_msg.lower() or "balance" in error_msg.lower():
                        raise InsufficientBalanceError(error_msg)
                    if "symbol" in error_msg.lower() and "not" in error_msg.lower():
                        raise SymbolNotFoundError(error_msg)
                    if "signature" in error_msg.lower():
                        logger.error("[SIGNATURE_ERROR] " + "=" * 50)
                        logger.error("[SIGNATURE_ERROR] SIGNATURE VERIFICATION FAILED")
                        logger.error("[SIGNATURE_ERROR] Checklist:")
                        logger.error("[SIGNATURE_ERROR]   1. API key and secret are correct (no extra spaces)")
                        logger.error("[SIGNATURE_ERROR]   2. API key has Perpetual Futures (Swap) permissions")
                        logger.error("[SIGNATURE_ERROR]   3. Server time is synchronized (within 5000ms of BingX)")
                        logger.error("[SIGNATURE_ERROR]   4. IP whitelist includes your server (if enabled)")
                        logger.error("[SIGNATURE_ERROR]   5. Parameters are sorted alphabetically before signing")
                        logger.error("[SIGNATURE_ERROR]   6. No nested JSON objects in params")
                        logger.error("[SIGNATURE_ERROR] " + "=" * 50)

                    raise BingXError(error_msg)

                return data

        except aiohttp.ClientError as e:
            logger.error(f"[NETWORK_ERROR] {type(e).__name__}: {e}")
            raise BingXError(f"Network error: {e}")

    async def test_connection(self) -> Tuple[bool, str]:
        """
        Test API connection and credentials.

        Tests both unsigned (public) and signed (private) endpoints.

        Returns:
            Tuple of (success, message)
        """
        try:
            # Step 1: Test unsigned endpoint (contracts list)
            logger.info("Testing public API connection...")
            response = await self._request(
                "GET", "/openApi/swap/v2/quote/contracts", signed=False
            )

            if response.get("code") != 0:
                return False, f"Public API error: {response.get('msg', 'Unknown error')}"

            logger.info("Public API connection successful")

            # Step 2: Test signed endpoint (balance) to verify API credentials
            logger.info("Testing signed API connection (verifying credentials)...")
            try:
                response = await self._request(
                    "GET", "/openApi/swap/v2/user/balance", signed=True
                )

                if response.get("code") != 0:
                    return False, f"Signed API error: {response.get('msg', 'Unknown error')}"

                logger.info("Signed API connection successful - credentials verified")
                return True, "API connection and credentials verified successfully"

            except BingXError as e:
                error_str = str(e).lower()
                if "signature" in error_str:
                    return False, f"Signature verification failed - please check your API secret. Error: {e}"
                elif "api" in error_str and "key" in error_str:
                    return False, f"API key error - please check your API key. Error: {e}"
                else:
                    return False, f"Signed API failed: {e}"

        except Exception as e:
            return False, f"Connection test failed: {e}"

    async def initialize_contracts_cache(self) -> bool:
        """
        Initialize the contracts cache from API.
        Should be called during bot startup to ensure symbol validation works.

        Per prompt Section 7:
        - Fetch contracts via GET /openApi/swap/v2/quote/contracts
        - Symbol is tradable ONLY IF: apiStateOpen == true AND status != 25
        - Maintain cached set: VALID_SYMBOLS

        Returns:
            True if successful, False otherwise
        """
        if self._contracts_initialized:
            return True

        success = await self.refresh_contracts_cache()
        if success:
            self._contracts_initialized = True
            logger.info(f"Contracts cache initialized: {len(self._valid_symbols)} valid symbols")
        else:
            logger.error("[CONTRACTS_INIT_ERROR] Failed to initialize contracts cache")

        return success

    async def refresh_contracts_cache(self) -> bool:
        """
        Refresh the contracts cache from API.

        Per prompt Section 7:
        - A symbol is tradable ONLY IF: apiStateOpen == true AND status != 25

        Returns:
            True if successful, False otherwise
        """
        try:
            response = await self._request(
                "GET", "/openApi/swap/v2/quote/contracts", signed=False
            )

            contracts = response.get("data", [])
            self._contracts.clear()
            self._valid_symbols.clear()

            for contract in contracts:
                symbol = contract.get("symbol", "")
                self._contracts[symbol] = contract

                # Per prompt Section 7: apiStateOpen == true AND status != 25
                api_state = contract.get("apiStateOpen")
                status = contract.get("status")

                # Check both conditions
                is_api_open = str(api_state).lower() == "true" or api_state is True
                is_status_valid = status != 25

                if is_api_open and is_status_valid:
                    self._valid_symbols.add(symbol)

            logger.info(f"Contracts cache refreshed: {len(self._contracts)} total, {len(self._valid_symbols)} tradable")
            return True

        except BingXError as e:
            logger.error(f"[CONTRACTS_ERROR] Failed to refresh contracts cache: {e}")
            return False

    def is_symbol_tradable(self, symbol: str) -> bool:
        """
        Check if symbol is in the VALID_SYMBOLS set.

        Per prompt Section 7: Reject signals NOT in this set.
        """
        return symbol in self._valid_symbols

    async def get_contract_info(self, symbol: str) -> Optional[Dict]:
        """
        Get contract information for a symbol.

        CRITICAL: Symbol MUST be in BingX Swap V2 format with dash: BASE-USDT

        Returns:
            Contract info or None if not found
        """
        # Check cache first
        if symbol in self._contracts:
            return self._contracts[symbol]

        # Refresh cache if symbol not found
        await self.refresh_contracts_cache()

        return self._contracts.get(symbol)

    async def validate_symbol(self, symbol: str) -> Tuple[bool, Optional[Dict], str]:
        """
        MANDATORY validation of symbol before ANY trade.

        Per prompt Section 7:
        - Symbol is tradable ONLY IF: apiStateOpen == true AND status != 25
        - Reject signals NOT in VALID_SYMBOLS set

        Args:
            symbol: Trading symbol in BASE-USDT format

        Returns:
            Tuple of (is_valid, contract_info, error_message)
        """
        logger.info(f"Validating symbol: {symbol}")

        # Ensure contracts cache is initialized
        if not self._contracts_initialized:
            logger.info("Initializing contracts cache for symbol validation...")
            init_success = await self.initialize_contracts_cache()
            if not init_success:
                error_msg = f"Failed to initialize contracts cache. Cannot validate symbol '{symbol}'. Trade skipped safely."
                logger.error(f"[SYMBOL_VALIDATION_ERROR] {error_msg}")
                return False, None, error_msg

        # Check if symbol is in VALID_SYMBOLS set
        if not self.is_symbol_tradable(symbol):
            contract = self._contracts.get(symbol)
            if contract is None:
                error_msg = f"Symbol '{symbol}' NOT FOUND in BingX contracts list. Trade skipped safely."
                logger.error(f"[SYMBOL_NOT_FOUND] {error_msg}")
                return False, None, error_msg
            else:
                # Symbol exists but not tradable (apiStateOpen or status issue)
                api_state = contract.get("apiStateOpen")
                status = contract.get("status")
                error_msg = f"Symbol '{symbol}' not tradable: apiStateOpen={api_state}, status={status}. Trade skipped safely."
                logger.error(f"[SYMBOL_NOT_TRADABLE] {error_msg}")
                return False, contract, error_msg

        contract = self._contracts.get(symbol)
        logger.info(f"Symbol '{symbol}' validated successfully - tradable")
        return True, contract, ""

    async def get_mark_price(self, symbol: str) -> Optional[float]:
        """
        Get current MARK PRICE for a symbol.

        CRITICAL per prompt Section 3:
        Before placing TRIGGER_LIMIT order, MUST fetch current MARK_PRICE.
        Use premiumIndex endpoint for accurate mark price.
        """
        try:
            response = await self._request(
                "GET",
                "/openApi/swap/v2/quote/premiumIndex",
                params={"symbol": symbol},
                signed=False,
            )

            data = response.get("data", {})
            if data:
                mark_price = float(data.get("markPrice", 0))
                if mark_price > 0:
                    logger.debug(f"[MARK_PRICE] {symbol}: {mark_price}")
                    return mark_price

            # Fallback to regular price endpoint
            logger.warning(f"Mark price not found for {symbol}, falling back to last price")
            return await self.get_current_price(symbol)

        except BingXError as e:
            logger.error(f"[MARK_PRICE_ERROR] Failed to get mark price for {symbol}: {e}")
            return None

    async def get_current_price(self, symbol: str) -> Optional[float]:
        """
        Get current LAST price for a symbol.
        """
        try:
            response = await self._request(
                "GET",
                "/openApi/swap/v2/quote/price",
                params={"symbol": symbol},
                signed=False,
            )

            data = response.get("data", {})
            if data:
                return float(data.get("price", 0))
            return None

        except BingXError as e:
            logger.error(f"[PRICE_ERROR] Failed to get price for {symbol}: {e}")
            return None

    async def get_available_balance(self) -> float:
        """
        Get available USDT balance for trading.
        """
        try:
            response = await self._request(
                "GET", "/openApi/swap/v2/user/balance", signed=True
            )

            balance_data = response.get("data", {}).get("balance", {})
            available = float(balance_data.get("availableMargin", 0))
            logger.debug(f"Available balance: {available} USDT")
            return available

        except BingXError as e:
            logger.error(f"[BALANCE_ERROR] Failed to get balance: {e}")
            return 0.0

    async def set_margin_type(self, symbol: str, margin_type: str = "CROSSED") -> bool:
        """
        Set margin type for a symbol. Should be called before placing orders.

        Per prompt Section 13: marginMode should be CROSS only.

        Args:
            symbol: Trading symbol in BASE-USDT format (e.g., "BTC-USDT")
            margin_type: "CROSSED" or "ISOLATED" (default: CROSSED)

        Returns:
            True if successful, False otherwise
        """
        if margin_type not in ("CROSSED", "ISOLATED"):
            logger.error(f"[MARGIN_ERROR] Invalid margin type '{margin_type}'. Must be 'CROSSED' or 'ISOLATED'.")
            return False

        try:
            logger.debug(f"[MARGIN] Setting margin type: symbol={symbol}, marginType={margin_type}")

            await self._request(
                "POST",
                "/openApi/swap/v2/trade/marginType",
                params={
                    "symbol": symbol,
                    "marginType": margin_type,
                },
                signed=True,
            )

            logger.info(f"Margin type set successfully for {symbol}: {margin_type}")
            return True

        except BingXError as e:
            # BingX returns error if margin type is already set to the requested value
            if "No need to change margin type" in str(e) or "margin type" in str(e).lower():
                logger.info(f"Margin type for {symbol} already set to {margin_type}")
                return True
            logger.error(f"[MARGIN_ERROR] Failed to set margin type for {symbol}: {e}")
            return False

    async def set_leverage(
        self, symbol: str, leverage: int, direction: str = "LONG"
    ) -> int:
        """
        Set leverage for a symbol. MUST succeed before placing any order.

        Args:
            symbol: Trading symbol in BASE-USDT format
            leverage: Desired leverage (INTEGER)
            direction: "LONG" or "SHORT" (sets leverage for this side)

        Returns:
            Actual leverage set (may be capped at max)

        Raises:
            LeverageSetError: If leverage setting fails - DO NOT proceed with order
        """
        # CRITICAL: Ensure leverage is integer, not string
        leverage = int(leverage)

        # Validate direction parameter
        if direction not in ("LONG", "SHORT"):
            raise LeverageSetError(f"Invalid side '{direction}'. Must be 'LONG' or 'SHORT'.")

        # Get max leverage for symbol
        contract = await self.get_contract_info(symbol)
        if contract:
            max_leverage = int(contract.get("maxLongLeverage", 125))
            if leverage > max_leverage:
                logger.warning(f"{symbol}: Requested {leverage}x, max is {max_leverage}x")
                feedback.log_leverage_fallback(symbol, leverage, max_leverage)
                leverage = max_leverage

        try:
            logger.debug(f"[LEVERAGE] Setting leverage: symbol={symbol}, leverage={leverage}, side={direction}")

            # Set leverage for the specified side only
            await self._request(
                "POST",
                "/openApi/swap/v2/trade/leverage",
                params={
                    "symbol": symbol,
                    "leverage": leverage,
                    "side": direction,
                },
                signed=True,
            )

            feedback.log_leverage_set(symbol, leverage)
            logger.info(f"Leverage set successfully for {symbol}: {leverage}x ({direction} side)")
            return leverage

        except BingXError as e:
            error_msg = f"CRITICAL: Failed to set leverage for {symbol}: {e}. Trade will NOT proceed."
            logger.error(error_msg)
            raise LeverageSetError(error_msg)

    def calculate_trigger_limit_prices(
        self,
        mark_price: float,
        direction: TradeDirection,
        trigger_offset: Optional[float] = None,
        limit_offset: Optional[float] = None,
    ) -> Tuple[float, float]:
        """
        Calculate safe TRIGGER_LIMIT price geometry.

        CRITICAL per prompt Section 3 - MANDATORY GEOMETRY:

        BUY (LONG):
            stopPrice  = mark * 1.0002  (slightly above)
            limitPrice = mark * 0.9995  (passive, below stop)
            Rule: limitPrice < stopPrice

        SELL (SHORT):
            stopPrice  = mark * 0.9998  (slightly below)
            limitPrice = mark * 1.0005  (passive, above stop)
            Rule: limitPrice > stopPrice

        workingType = MARK_PRICE
        timeInForce = GTC

        IGNORE signal entry prices - they are informational only.

        Args:
            mark_price: Current mark price
            direction: LONG or SHORT
            trigger_offset: Custom trigger offset (default from settings)
            limit_offset: Custom limit offset (default from settings)

        Returns:
            Tuple of (stopPrice, limitPrice)
        """
        trigger_off = trigger_offset or self.trigger_offset
        limit_off = limit_offset or self.limit_offset

        if direction == TradeDirection.LONG:
            # BUY: stopPrice slightly above mark, limitPrice below
            stop_price = mark_price * (1 + trigger_off)   # e.g., mark * 1.0002
            limit_price = mark_price * (1 - limit_off)    # e.g., mark * 0.9995
        else:  # SHORT
            # SELL: stopPrice slightly below mark, limitPrice above
            stop_price = mark_price * (1 - trigger_off)   # e.g., mark * 0.9998
            limit_price = mark_price * (1 + limit_off)    # e.g., mark * 1.0005

        logger.debug(f"[TRIGGER_LIMIT_GEOMETRY] direction={direction.value}, mark={mark_price}, stop={stop_price}, limit={limit_price}")

        return stop_price, limit_price

    async def place_trigger_limit_order(
        self,
        symbol: str,
        direction: TradeDirection,
        quantity: float,
    ) -> Optional[str]:
        """
        Place a TRIGGER_LIMIT entry order using safe price geometry.

        CRITICAL per prompt Section 4 - ORDER STRUCTURE:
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

        NO extra fields.
        NO JSON-encoded sub-objects (TP/SL must NOT be included).

        Args:
            symbol: Trading symbol in BASE-USDT format
            direction: LONG or SHORT
            quantity: Order quantity

        Returns:
            Order ID if successful
        """
        # Get current mark price
        mark_price = await self.get_mark_price(symbol)
        if not mark_price:
            logger.error(f"[TRIGGER_LIMIT] Cannot place order: failed to get mark price for {symbol}")
            raise OrderFailedError(f"Failed to get mark price for {symbol}")

        # Calculate safe trigger/limit prices
        stop_price, limit_price = self.calculate_trigger_limit_prices(mark_price, direction)

        side = "BUY" if direction == TradeDirection.LONG else "SELL"
        position_side = "LONG" if direction == TradeDirection.LONG else "SHORT"

        logger.info(f"[TRIGGER_LIMIT] Placing order: {symbol} {side} stop={stop_price:.8f} limit={limit_price:.8f} qty={quantity}")
        feedback.log_order_placed(self.ORDER_TYPE, symbol, side, stop_price, quantity)

        # Build FLAT params dict - NO nested objects, NO TP/SL
        params = {
            "symbol": symbol,
            "side": side,
            "positionSide": position_side,
            "type": "TRIGGER_LIMIT",
            "stopPrice": stop_price,
            "price": limit_price,
            "quantity": quantity,
            "workingType": "MARK_PRICE",
            "timeInForce": "GTC",
        }

        try:
            response = await self._request(
                "POST", "/openApi/swap/v2/trade/order", params=params, signed=True
            )

            order_data = response.get("data", {}).get("order", {})
            order_id = order_data.get("orderId")

            if order_id:
                logger.info(f"[TRIGGER_LIMIT] Order placed successfully: {order_id}")
                
                # Create state for hybrid fill detection
                self._state_manager.create_state(str(order_id), symbol)
                
                return str(order_id)

            logger.error(f"[TRIGGER_LIMIT] Order response missing orderId: {response}")
            return None

        except BingXError as e:
            logger.error(f"[TRIGGER_LIMIT_FAILED] {symbol} {side} stop={stop_price} limit={limit_price} qty={quantity}: {e}")
            raise OrderFailedError(str(e))

    async def query_order_status(self, symbol: str, order_id: str) -> str:
        """
        Query order status.

        Returns status string: "NEW", "FILLED", "CANCELED", "REJECTED", "EXPIRED", etc.
        """
        try:
            response = await self._request(
                "GET",
                "/openApi/swap/v2/trade/order",
                params={
                    "symbol": symbol,
                    "orderId": order_id,
                },
                signed=True,
            )

            order_data = response.get("data", {}).get("order", {})
            status = order_data.get("status", "").upper()
            logger.debug(f"[ORDER_STATUS] {order_id}: {status}")
            return status

        except BingXError as e:
            logger.error(f"[ORDER_STATUS_ERROR] Failed to get order status for {order_id}: {e}")
            return "UNKNOWN"

    async def _rest_poll_status(self, symbol: str, order_id: str):
        """
        REST polling for order status (fallback).
        
        Per prompt Part 5 (REST Fallback):
        - If WS disconnects or no WS event, continue REST polling
        - REST stops when WS reports a terminal state
        """
        state = self._state_manager.get_state(order_id)
        
        while state and not state.is_terminal():
            try:
                status = await self.query_order_status(symbol, order_id)
                
                # Update state manager (handles first-wins)
                if status in TERMINAL_STATUSES:
                    # Try to get fill price for FILLED orders
                    fill_price = None
                    if status == FILLED_STATUS:
                        # Query full order details for fill price
                        try:
                            response = await self._request(
                                "GET",
                                "/openApi/swap/v2/trade/order",
                                params={"symbol": symbol, "orderId": order_id},
                                signed=True,
                            )
                            order_data = response.get("data", {}).get("order", {})
                            fill_price = float(order_data.get("avgPrice", 0)) or None
                        except:
                            pass
                    
                    self._state_manager.update_from_rest(order_id, status, fill_price)
                    break
                
            except Exception as e:
                logger.error(f"[REST_POLL] Error polling status for {order_id}: {e}")
            
            # Poll interval per prompt
            await asyncio.sleep(self.REST_POLL_INTERVAL)

    async def wait_until_filled_hybrid(self, symbol: str, order_id: str) -> bool:
        """
        Wait until order is filled using HYBRID WebSocket + REST detection.
        
        CRITICAL v4.4 (Parts 3-6):
        - WS is primary feed for speed
        - REST polling as fallback (runs concurrently)
        - Both feed the same state machine
        - First terminal event wins
        - No duplicate TP/SL placements
        
        Args:
            symbol: Trading symbol
            order_id: Order ID to wait for
            
        Returns:
            True if FILLED, False if CANCELED/REJECTED/EXPIRED
        """
        logger.info(f"[HYBRID_WAIT] Starting hybrid fill detection for {order_id}")
        
        # Ensure state exists
        state = self._state_manager.get_state(order_id)
        if not state:
            state = self._state_manager.create_state(order_id, symbol)
        
        # Start REST polling as fallback (runs concurrently with WS)
        rest_task = asyncio.create_task(self._rest_poll_status(symbol, order_id))
        
        try:
            # Wait for terminal state (either WS or REST will resolve this)
            final_status = await self._state_manager.wait_for_terminal(order_id)
            
            if final_status == FILLED_STATUS:
                logger.info(f"[HYBRID_WAIT] Order {order_id} FILLED")
                feedback.log_order_filled(order_id, state.fill_price or 0)
                return True
            else:
                logger.warning(f"[HYBRID_WAIT] Order {order_id} {final_status}")
                feedback.log_order_cancelled(order_id, final_status)
                return False
                
        finally:
            # Cancel REST task if still running
            if not rest_task.done():
                rest_task.cancel()
                try:
                    await rest_task
                except asyncio.CancelledError:
                    pass

    async def wait_until_filled(self, symbol: str, order_id: str) -> bool:
        """
        Wait until order is filled.
        
        v4.4: Uses hybrid WebSocket + REST detection when available.
        Falls back to REST-only if WS not connected.

        CRITICAL per prompt Section 9:
        - NO fixed timeout
        - Let BingX decide
        - Return True if FILLED
        - Return False if CANCELED, REJECTED, EXPIRED

        Args:
            symbol: Trading symbol
            order_id: Order ID to wait for

        Returns:
            True if FILLED, False if CANCELED/REJECTED/EXPIRED
        """
        # Use hybrid detection (includes REST fallback)
        return await self.wait_until_filled_hybrid(symbol, order_id)

    async def place_take_profit(
        self,
        symbol: str,
        direction: TradeDirection,
        tp_price: float,
    ) -> Optional[str]:
        """
        Place TAKE_PROFIT_MARKET order.

        CRITICAL per prompt Section 11:
        {
          "symbol": symbol,
          "side": opposite_side,
          "positionSide": position_side,
          "type": "TAKE_PROFIT_MARKET",
          "stopPrice": tp_price,
          "closePosition": True,
          "workingType": "MARK_PRICE"
        }
        """
        # TP uses opposite side to close position
        opposite_side = "SELL" if direction == TradeDirection.LONG else "BUY"
        position_side = "LONG" if direction == TradeDirection.LONG else "SHORT"

        logger.debug(f"[TP] Placing TAKE_PROFIT_MARKET: {symbol} {opposite_side} @ {tp_price}")

        params = {
            "symbol": symbol,
            "side": opposite_side,
            "positionSide": position_side,
            "type": "TAKE_PROFIT_MARKET",
            "stopPrice": tp_price,
            "closePosition": "true",
            "workingType": "MARK_PRICE",
        }

        try:
            response = await self._request(
                "POST", "/openApi/swap/v2/trade/order", params=params, signed=True
            )

            order_data = response.get("data", {}).get("order", {})
            order_id = order_data.get("orderId")

            if order_id:
                logger.info(f"[TP] Take Profit order placed: {order_id}")
                return str(order_id)

            return None

        except BingXError as e:
            logger.error(f"[TP_FAILED] {symbol} @ {tp_price}: {e}")
            return None

    async def place_stop_loss(
        self,
        symbol: str,
        direction: TradeDirection,
        sl_price: float,
    ) -> Optional[str]:
        """
        Place STOP_MARKET order.

        CRITICAL per prompt Section 11:
        {
          "symbol": symbol,
          "side": opposite_side,
          "positionSide": position_side,
          "type": "STOP_MARKET",
          "stopPrice": sl_price,
          "closePosition": True,
          "workingType": "MARK_PRICE"
        }
        """
        # SL uses opposite side to close position
        opposite_side = "SELL" if direction == TradeDirection.LONG else "BUY"
        position_side = "LONG" if direction == TradeDirection.LONG else "SHORT"

        logger.debug(f"[SL] Placing STOP_MARKET: {symbol} {opposite_side} @ {sl_price}")

        params = {
            "symbol": symbol,
            "side": opposite_side,
            "positionSide": position_side,
            "type": "STOP_MARKET",
            "stopPrice": sl_price,
            "closePosition": "true",
            "workingType": "MARK_PRICE",
        }

        try:
            response = await self._request(
                "POST", "/openApi/swap/v2/trade/order", params=params, signed=True
            )

            order_data = response.get("data", {}).get("order", {})
            order_id = order_data.get("orderId")

            if order_id:
                logger.info(f"[SL] Stop Loss order placed: {order_id}")
                return str(order_id)

            return None

        except BingXError as e:
            logger.error(f"[SL_FAILED] {symbol} @ {sl_price}: {e}")
            return None

    def arm_tp_sl_non_blocking(
        self,
        symbol: str,
        order_id: str,
        direction: TradeDirection,
        tp_price: Optional[float],
        sl_price: Optional[float],
        loop: asyncio.AbstractEventLoop,
    ):
        """
        Non-blocking TP/SL arming with hybrid fill detection.

        CRITICAL v4.4:
        - Uses hybrid WS+REST fill detection
        - TP/SL placed only once (via state manager)
        - No duplicate TP/SL per Part 6

        CRITICAL per prompt Section 10:
        - Wait until entry order is FILLED
        - ONLY THEN place TP and SL orders

        Uses a daemon thread so it doesn't block the main execution.

        Args:
            symbol: Trading symbol
            order_id: Entry order ID to wait for
            direction: Trade direction
            tp_price: Take profit price
            sl_price: Stop loss price
            loop: Event loop to run async operations
        """

        def _arm_tp_sl():
            """Inner function to run in thread."""
            async def _async_arm():
                try:
                    # Wait for entry to fill using hybrid detection
                    filled = await self.wait_until_filled_hybrid(symbol, order_id)

                    if not filled:
                        logger.warning(f"[ARM_TP_SL] Entry order {order_id} not filled, skipping TP/SL")
                        return

                    # Check if TP/SL already placed (per Part 6 - no duplicates)
                    state = self._state_manager.get_state(order_id)
                    if state and not state.mark_tp_sl_placed():
                        logger.warning(f"[ARM_TP_SL] TP/SL already placed for {order_id}, skipping")
                        return

                    # Entry filled - now place TP/SL
                    logger.info(f"[ARM_TP_SL] Entry filled, placing TP/SL for {symbol}")

                    if tp_price:
                        await self.place_take_profit(symbol, direction, tp_price)

                    if sl_price:
                        await self.place_stop_loss(symbol, direction, sl_price)

                    logger.info(f"[ARM_TP_SL] TP/SL armed successfully for {symbol}")

                except Exception as e:
                    logger.error(f"[ARM_TP_SL_ERROR] Failed to arm TP/SL for {order_id}: {e}")

            # Run the async function in the provided event loop
            asyncio.run_coroutine_threadsafe(_async_arm(), loop)

        # Start daemon thread
        thread = Thread(target=_arm_tp_sl, daemon=True)
        thread.start()
        logger.info(f"[ARM_TP_SL] Started non-blocking TP/SL arming for order {order_id}")

    async def get_order_status(self, symbol: str, order_id: str) -> OrderStatus:
        """
        Get order status mapped to OrderStatus enum.
        """
        status_str = await self.query_order_status(symbol, order_id)

        status_map = {
            "NEW": OrderStatus.PENDING,
            "PENDING": OrderStatus.PENDING,
            "PARTIALLY_FILLED": OrderStatus.PARTIALLY_FILLED,
            "FILLED": OrderStatus.FILLED,
            "CANCELED": OrderStatus.CANCELLED,
            "CANCELLED": OrderStatus.CANCELLED,
            "REJECTED": OrderStatus.FAILED,
            "EXPIRED": OrderStatus.CANCELLED,
            "FAILED": OrderStatus.FAILED,
        }

        return status_map.get(status_str, OrderStatus.PENDING)

    async def cancel_order(self, symbol: str, order_id: str) -> bool:
        """
        Cancel an order.
        """
        try:
            await self._request(
                "DELETE",
                "/openApi/swap/v2/trade/order",
                params={
                    "symbol": symbol,
                    "orderId": order_id,
                },
                signed=True,
            )

            feedback.log_order_cancelled(order_id)
            return True

        except BingXError as e:
            logger.error(f"[CANCEL_ORDER_ERROR] Failed to cancel order {order_id}: {e}")
            return False

    def calculate_quantity(
        self, position_usdt: float, price: float, contract_info: Optional[Dict] = None,
        leverage: int = 1
    ) -> float:
        """
        Calculate order quantity from USDT amount.
        
        CRITICAL v9.0 FIX:
        - Correct formula: quantity = (margin * leverage) / price
        - Example: margin=1 USDT, leverage=50x, price=0.5
                   => exposure=50 USDT, quantity=100 contracts

        Args:
            position_usdt: Position margin in USDT
            price: Current/entry price
            contract_info: Optional contract info for precision
            leverage: Leverage multiplier (default 1 for backward compatibility)

        Returns:
            Quantity adjusted for contract specifications
        """
        # v9.0 FIX: Calculate exposure first (margin * leverage)
        exposure_usdt = position_usdt * leverage
        
        # Then calculate quantity from exposure
        quantity = exposure_usdt / price
        
        logger.debug(
            f"[QUANTITY_CALC] margin={position_usdt} USDT, leverage={leverage}x, "
            f"price={price} => exposure={exposure_usdt} USDT, quantity={quantity}"
        )

        # Adjust for contract precision if available
        if contract_info:
            size_precision = contract_info.get("quantityPrecision", 4)
            quantity = round(quantity, size_precision)

            # Check minimum quantity
            min_qty = float(contract_info.get("minQty", 0))
            if quantity < min_qty:
                logger.warning(f"Quantity {quantity} below minimum {min_qty}")
                quantity = min_qty
                
            # Check maximum quantity
            max_qty = contract_info.get("maxQty")
            if max_qty and quantity > float(max_qty):
                logger.warning(f"Quantity {quantity} above maximum {max_qty}")
                quantity = float(max_qty)
        else:
            quantity = round(quantity, 4)

        return quantity

    @staticmethod
    def estimate_worst_fee(usdt: float, leverage: int, taker_fee: float = 0.0005) -> float:
        """
        Estimate worst-case taker fees for a position.

        Fees = (usdt * leverage) * taker_fee

        Args:
            usdt: Position size in USDT
            leverage: Leverage multiplier
            taker_fee: Taker fee rate (default: 0.05% = 0.0005)

        Returns:
            Estimated fee in USDT (rounded to 4 decimals)
        """
        return round(usdt * leverage * taker_fee, 4)

    def get_permissions_summary(self) -> str:
        """Return human-readable permissions summary."""
        return """
    +-----------------------------------------------------------------+
    |                    BINGX API PERMISSIONS                         |
    +-----------------------------------------------------------------+
    | CAN place futures trades (TRIGGER_LIMIT ORDERS ONLY)            |
    | CAN set leverage and margin type                                |
    | CAN check available balance                                     |
    | CAN read market prices and mark prices                          |
    | CANNOT use LIMIT or MARKET orders for entry (strict policy)     |
    | CANNOT withdraw funds                                           |
    | CANNOT access wallet                                            |
    | CANNOT access personal account data                             |
    | CANNOT transfer funds                                           |
    +-----------------------------------------------------------------+

    v4.4 FEATURES:
    - Hybrid WebSocket + REST fill detection
    - WS primary for speed, REST fallback for reliability
    - No duplicate TP/SL placements guaranteed

    TRADING POLICY: Only TRIGGER_LIMIT orders for entry
    TP/SL: Placed ONLY AFTER entry is FILLED
    RECOMMENDATION: Create API key with TRADING-ONLY permissions
    and enable IP whitelist in BingX dashboard.
        """
