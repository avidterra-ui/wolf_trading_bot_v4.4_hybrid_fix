"""
WebSocket client for Wolf Trading Bot v6.0.
Implements real-time order status updates via BingX WebSocket API.

CRITICAL v4.4 REQUIREMENTS (Part 4 - WS Role):
- Listen for order updates
- Detect FILLED, CANCELED, REJECTED, EXPIRED
- On FILLED mark resolved and trigger TP/SL immediately
- WS only signals state, does NOT place orders or compute prices

Per prompt Part 3 (Hybrid Model):
- WS is the PRIMARY feed for speed
- REST is the fallback
- Both feed the same state machine
- Ensure no duplicate TP/SL placements

Per prompt Part 8 (Non-breaking guarantees):
- Keep existing TRIGGER_LIMIT logic
- Additive integration only

v6.0 FIX: Proper handling of binary WebSocket messages
- Binary messages (bytes) are now properly detected
- Gzip-compressed data is decompressed BEFORE decoding
- Fixes the 0x8b UTF-8 decode error
- Uses encoding_utils for consistent message handling
"""

import asyncio
import json
import time
import hmac
import hashlib
import gzip
from typing import Optional, Dict, Callable, Any, Union
from urllib.parse import urlencode

try:
    import websockets
    from websockets.exceptions import ConnectionClosed, ConnectionClosedError
    WEBSOCKETS_AVAILABLE = True
except ImportError:
    WEBSOCKETS_AVAILABLE = False
    websockets = None
    ConnectionClosed = Exception
    ConnectionClosedError = Exception

try:
    from .order_state import get_state_manager, TERMINAL_STATUSES, FILLED_STATUS
    from .utils.logging_setup import get_logger
    from .utils.encoding_utils import (
        is_gzip_compressed,
        decompress_if_needed,
        safe_decode,
        handle_websocket_message,
    )
except ImportError:
    from order_state import get_state_manager, TERMINAL_STATUSES, FILLED_STATUS
    import logging
    def get_logger(name):
        return logging.getLogger(name)
    # Fallback implementations for standalone testing
    def is_gzip_compressed(data):
        return data and len(data) >= 2 and data[0] == 0x1f and data[1] == 0x8b
    def decompress_if_needed(data):
        if is_gzip_compressed(data):
            try:
                return gzip.decompress(data)
            except:
                pass
        return data
    def safe_decode(data, encoding='utf-8'):
        if isinstance(data, str):
            return data
        if not data:
            return ""
        if is_gzip_compressed(data):
            data = decompress_if_needed(data)
        try:
            return data.decode(encoding)
        except:
            return data.decode('latin-1', errors='replace')
    def handle_websocket_message(data):
        if data is None:
            return None
        if isinstance(data, str):
            return data
        if isinstance(data, bytes):
            return safe_decode(data)
        return str(data) if data else None

logger = get_logger(__name__)


# BingX WebSocket endpoints
WS_BASE_URL = "wss://open-api-swap.bingx.com/swap-market"
WS_PRIVATE_URL = "wss://open-api-swap.bingx.com/swap-market"


class BingXWebSocketClient:
    """
    WebSocket client for BingX order status updates.
    
    CRITICAL v4.4 (Part 4 - WS Role):
    - Listen for order updates
    - Detect FILLED, CANCELED, REJECTED, EXPIRED
    - On FILLED mark resolved and trigger TP/SL immediately
    - WS only signals state, does NOT place orders
    
    This client feeds into the shared OrderStateManager.
    """
    
    def __init__(
        self,
        api_key: str,
        api_secret: str,
        on_order_update: Optional[Callable[[Dict], None]] = None,
    ):
        """
        Initialize WebSocket client.
        
        Args:
            api_key: BingX API key
            api_secret: BingX API secret
            on_order_update: Optional callback for order updates
        """
        if not WEBSOCKETS_AVAILABLE:
            logger.warning("[WS] websockets library not available - WS features disabled")
        
        self.api_key = api_key
        self.api_secret = api_secret
        self.on_order_update = on_order_update
        
        self._ws: Optional[Any] = None
        self._running = False
        self._reconnect_delay = 1  # Start with 1 second
        self._max_reconnect_delay = 60  # Max 60 seconds
        self._listen_key: Optional[str] = None
        self._last_ping_time = 0
        self._ping_interval = 5  # Ping every 5 seconds per BingX docs
        
        # State manager for coordinating with REST
        self._state_manager = get_state_manager()
        
        # Track subscribed symbols for order updates
        self._subscribed_symbols: set = set()
        
        # Connection task
        self._connection_task: Optional[asyncio.Task] = None
    
    def _generate_signature(self, params: Dict[str, Any]) -> str:
        """Generate signature for WebSocket authentication."""
        # Add timestamp
        params['timestamp'] = int(time.time() * 1000)
        
        # Sort params and create query string
        sorted_params = dict(sorted(params.items()))
        query_string = urlencode(sorted_params)
        
        # Sign with HMAC-SHA256
        signature = hmac.new(
            self.api_secret.encode('utf-8'),
            query_string.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()
        
        return signature
    
    async def _send_ping(self):
        """Send ping to keep connection alive."""
        if self._ws:
            try:
                await self._ws.send("Ping")
                self._last_ping_time = time.time()
                logger.debug("[WS] Sent ping")
            except Exception as e:
                logger.error(f"[WS] Failed to send ping: {e}")
    
    async def _handle_message(self, message: Union[str, bytes]):
        """
        Handle incoming WebSocket message.
        
        Per prompt Part 4 (WS Role):
        - Detect FILLED, CANCELED, REJECTED, EXPIRED
        - On FILLED mark resolved and trigger TP/SL
        
        FIXED v6.0: Properly handles binary messages (bytes) with gzip compression.
        This fixes the 0x8b UTF-8 decode error that was occurring when BingX
        sends gzip-compressed binary data.
        """
        try:
            # CRITICAL v6.0: Handle binary messages properly
            # BingX can send gzip-compressed binary data which looks like bytes
            # with magic number 0x1f 0x8b at the start
            
            if isinstance(message, bytes):
                # Binary message - check for compression
                logger.debug(f"[WS] Received binary message ({len(message)} bytes)")
                
                # Use safe handling from encoding_utils
                text_message = handle_websocket_message(message)
                if not text_message:
                    logger.debug("[WS] Could not decode binary message")
                    return
                message = text_message
            
            # Handle Pong response
            if message == "Pong":
                logger.debug("[WS] Received pong")
                return
            
            # Parse JSON
            try:
                data = json.loads(message)
            except json.JSONDecodeError:
                logger.debug(f"[WS] Non-JSON message: {message[:100] if message else 'empty'}")
                return
            
            # Handle different message types
            if isinstance(data, dict):
                # Check for order updates
                if 'e' in data:
                    event_type = data.get('e', '')
                    
                    if event_type == 'ORDER_TRADE_UPDATE':
                        await self._handle_order_update(data)
                    elif event_type == 'ACCOUNT_UPDATE':
                        logger.debug(f"[WS] Account update received")
                    else:
                        logger.debug(f"[WS] Event type: {event_type}")
                
                # Check for subscription confirmation
                elif 'id' in data and 'result' in data:
                    logger.info(f"[WS] Subscription confirmed: {data}")
                
                # Check for error
                elif 'code' in data and data.get('code') != 0:
                    logger.error(f"[WS] Error message: {data}")
        
        except Exception as e:
            logger.error(f"[WS] Error handling message: {e}")
    
    async def _handle_order_update(self, data: Dict):
        """
        Handle order update event.
        
        CRITICAL v4.4 (Part 4 - WS Role):
        - Detect FILLED, CANCELED, REJECTED, EXPIRED
        - On FILLED mark resolved and trigger TP/SL immediately
        - WS only signals state
        """
        try:
            order_data = data.get('o', {})
            
            order_id = str(order_data.get('i', ''))  # orderId
            symbol = order_data.get('s', '')  # symbol
            status = order_data.get('X', '').upper()  # status
            side = order_data.get('S', '')  # side
            order_type = order_data.get('o', '')  # order type
            avg_price = float(order_data.get('ap', 0))  # average price
            filled_qty = float(order_data.get('z', 0))  # filled quantity
            
            logger.info(f"[WS] Order update: {order_id} {symbol} {status} @ {avg_price}")
            
            # Update state manager (this handles first-wins logic)
            fill_price = avg_price if status == FILLED_STATUS else None
            accepted = self._state_manager.update_from_ws(order_id, status, fill_price)
            
            if accepted:
                logger.info(f"[WS] State update accepted for {order_id}: {status}")
                
                # Call custom callback if provided
                if self.on_order_update:
                    try:
                        self.on_order_update({
                            'order_id': order_id,
                            'symbol': symbol,
                            'status': status,
                            'side': side,
                            'order_type': order_type,
                            'avg_price': avg_price,
                            'filled_qty': filled_qty,
                            'source': 'websocket',
                        })
                    except Exception as e:
                        logger.error(f"[WS] Callback error: {e}")
            else:
                logger.debug(f"[WS] State update rejected for {order_id} (already resolved)")
        
        except Exception as e:
            logger.error(f"[WS] Error handling order update: {e}")
    
    async def _subscribe_user_data(self):
        """Subscribe to user data stream (order updates)."""
        if not self._ws:
            return
        
        try:
            # Subscribe to account order updates
            subscribe_msg = {
                "id": int(time.time() * 1000),
                "reqType": "sub",
                "dataType": "ACCOUNT_UPDATE",
            }
            
            await self._ws.send(json.dumps(subscribe_msg))
            logger.info("[WS] Subscribed to ACCOUNT_UPDATE")
            
            # Also subscribe to order trade updates
            order_subscribe = {
                "id": int(time.time() * 1000) + 1,
                "reqType": "sub",
                "dataType": "ORDER_TRADE_UPDATE",
            }
            
            await self._ws.send(json.dumps(order_subscribe))
            logger.info("[WS] Subscribed to ORDER_TRADE_UPDATE")
            
        except Exception as e:
            logger.error(f"[WS] Failed to subscribe: {e}")
    
    async def _connection_loop(self):
        """Main connection loop with auto-reconnect."""
        while self._running:
            try:
                # Build authenticated WebSocket URL
                timestamp = int(time.time() * 1000)
                params = {
                    'apiKey': self.api_key,
                    'timestamp': timestamp,
                }
                
                signature = hmac.new(
                    self.api_secret.encode('utf-8'),
                    urlencode(sorted(params.items())).encode('utf-8'),
                    hashlib.sha256
                ).hexdigest()
                
                params['signature'] = signature
                
                ws_url = f"{WS_PRIVATE_URL}?{urlencode(params)}"
                
                logger.info("[WS] Connecting to BingX WebSocket...")
                
                async with websockets.connect(ws_url, ping_interval=None) as ws:
                    self._ws = ws
                    self._reconnect_delay = 1  # Reset on successful connection
                    
                    logger.info("[WS] Connected to BingX WebSocket")
                    
                    # Subscribe to user data
                    await self._subscribe_user_data()
                    
                    # Message handling loop
                    while self._running:
                        try:
                            # Send ping periodically
                            if time.time() - self._last_ping_time > self._ping_interval:
                                await self._send_ping()
                            
                            # Wait for message with timeout
                            try:
                                message = await asyncio.wait_for(ws.recv(), timeout=1.0)
                                await self._handle_message(message)
                            except asyncio.TimeoutError:
                                continue  # Just loop and check ping
                        
                        except ConnectionClosed as e:
                            logger.warning(f"[WS] Connection closed: {e}")
                            break
                        except Exception as e:
                            logger.error(f"[WS] Error in message loop: {e}")
                            break
            
            except ConnectionClosedError as e:
                logger.warning(f"[WS] Connection closed: {e}")
            except Exception as e:
                logger.error(f"[WS] Connection error: {e}")
            
            finally:
                self._ws = None
            
            # Reconnect with exponential backoff
            if self._running:
                logger.info(f"[WS] Reconnecting in {self._reconnect_delay}s...")
                await asyncio.sleep(self._reconnect_delay)
                self._reconnect_delay = min(self._reconnect_delay * 2, self._max_reconnect_delay)
    
    async def start(self):
        """Start the WebSocket connection."""
        if not WEBSOCKETS_AVAILABLE:
            logger.warning("[WS] websockets library not available - skipping WS start")
            return False
        
        if self._running:
            logger.warning("[WS] Already running")
            return True
        
        self._running = True
        self._connection_task = asyncio.create_task(self._connection_loop())
        logger.info("[WS] WebSocket client started")
        return True
    
    async def stop(self):
        """Stop the WebSocket connection."""
        self._running = False
        
        if self._ws:
            try:
                await self._ws.close()
            except:
                pass
            self._ws = None
        
        if self._connection_task:
            self._connection_task.cancel()
            try:
                await self._connection_task
            except asyncio.CancelledError:
                pass
            self._connection_task = None
        
        logger.info("[WS] WebSocket client stopped")
    
    def is_connected(self) -> bool:
        """Check if WebSocket is connected."""
        return self._ws is not None and not self._ws.closed
    
    async def wait_for_fill(
        self,
        order_id: str,
        symbol: str,
        timeout: Optional[float] = None,
    ) -> bool:
        """
        Wait for an order to be filled using hybrid detection.
        
        This method coordinates with REST polling through the shared state manager.
        The first source (WS or REST) to report FILLED wins.
        
        Args:
            order_id: Order ID to wait for
            symbol: Trading symbol
            timeout: Optional timeout in seconds
            
        Returns:
            True if FILLED, False otherwise
        """
        # Create state if not exists
        state = self._state_manager.get_state(order_id)
        if not state:
            state = self._state_manager.create_state(order_id, symbol)
        
        # Wait for terminal state
        final_status = await self._state_manager.wait_for_terminal(order_id, timeout)
        
        return final_status == FILLED_STATUS


# Singleton instance
_ws_client: Optional[BingXWebSocketClient] = None


def get_ws_client() -> Optional[BingXWebSocketClient]:
    """Get the global WebSocket client instance."""
    return _ws_client


def init_ws_client(api_key: str, api_secret: str, on_order_update: Optional[Callable] = None) -> BingXWebSocketClient:
    """Initialize the global WebSocket client."""
    global _ws_client
    if _ws_client is None:
        _ws_client = BingXWebSocketClient(api_key, api_secret, on_order_update)
    return _ws_client


__all__ = [
    'BingXWebSocketClient',
    'get_ws_client',
    'init_ws_client',
    'WEBSOCKETS_AVAILABLE',
]
