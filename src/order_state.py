"""
Shared order state management for Wolf Trading Bot v4.4.
Implements the hybrid WebSocket + REST fill detection state machine.

CRITICAL v4.4 REQUIREMENTS (Part 6 - Shared Order State):
- order_state dict with keys: resolved (bool), status (str|None)
- Both WS and REST update this state
- First terminal event wins
- TP/SL placed only once
- Subsequent events ignored

Per prompt Part 3 (Hybrid Model):
- WS primary, REST fallback
- Both update the same state
- No duplicate TP/SL
"""

import asyncio
from threading import Lock
from typing import Dict, Optional, Callable, Any
from dataclasses import dataclass, field
from datetime import datetime

try:
    from .utils.logging_setup import get_logger
except ImportError:
    import logging
    def get_logger(name):
        return logging.getLogger(name)

logger = get_logger(__name__)


# Terminal order statuses (order is final - no more updates needed)
TERMINAL_STATUSES = frozenset({
    "FILLED",
    "CANCELED", 
    "CANCELLED",  # BingX uses both spellings
    "REJECTED",
    "EXPIRED",
})

# Positive terminal status (order filled successfully)
FILLED_STATUS = "FILLED"


@dataclass
class OrderState:
    """
    Shared state for a single order.
    
    Per prompt Part 6:
    - resolved: False initially, True when terminal state reached
    - status: None initially, then the terminal status
    - Both WS and REST can update this
    - First terminal event wins
    - TP/SL placed only once
    """
    order_id: str
    symbol: str
    resolved: bool = False
    status: Optional[str] = None
    fill_price: Optional[float] = None
    fill_time: Optional[datetime] = None
    tp_sl_placed: bool = False
    created_at: datetime = field(default_factory=datetime.now)
    
    # Lock for thread-safe updates (WS and REST may run concurrently)
    _lock: Lock = field(default_factory=Lock, repr=False)
    
    # Callbacks for state changes
    _on_filled_callbacks: list = field(default_factory=list, repr=False)
    _on_terminal_callbacks: list = field(default_factory=list, repr=False)
    
    def try_update_status(self, new_status: str, fill_price: Optional[float] = None) -> bool:
        """
        Try to update the order status.
        
        Per prompt Part 6: First terminal event wins.
        
        Args:
            new_status: The new status to set
            fill_price: Optional fill price if FILLED
            
        Returns:
            True if this update was accepted (first terminal event)
            False if already resolved (subsequent events ignored)
        """
        with self._lock:
            # Already resolved - ignore subsequent events
            if self.resolved:
                logger.debug(f"[ORDER_STATE] Order {self.order_id} already resolved as {self.status}, ignoring {new_status}")
                return False
            
            new_status = new_status.upper()
            
            # Check if this is a terminal status
            if new_status in TERMINAL_STATUSES:
                self.resolved = True
                self.status = new_status
                self.fill_time = datetime.now()
                
                if fill_price is not None:
                    self.fill_price = fill_price
                
                logger.info(f"[ORDER_STATE] Order {self.order_id} resolved: {new_status}")
                
                # Trigger callbacks outside the lock
                callbacks_to_run = []
                
                if new_status == FILLED_STATUS:
                    callbacks_to_run.extend(self._on_filled_callbacks)
                
                callbacks_to_run.extend(self._on_terminal_callbacks)
                
                return True, callbacks_to_run
            
            # Non-terminal status update (e.g., PENDING -> PARTIALLY_FILLED)
            self.status = new_status
            logger.debug(f"[ORDER_STATE] Order {self.order_id} status updated: {new_status}")
            return False, []
    
    def mark_tp_sl_placed(self) -> bool:
        """
        Mark that TP/SL has been placed for this order.
        
        Per prompt Part 6: TP/SL placed only once.
        
        Returns:
            True if this call set the flag (first call)
            False if already placed (duplicate call)
        """
        with self._lock:
            if self.tp_sl_placed:
                logger.debug(f"[ORDER_STATE] TP/SL already placed for {self.order_id}, skipping")
                return False
            
            self.tp_sl_placed = True
            logger.info(f"[ORDER_STATE] TP/SL placement recorded for {self.order_id}")
            return True
    
    def is_filled(self) -> bool:
        """Check if order is filled."""
        return self.resolved and self.status == FILLED_STATUS
    
    def is_terminal(self) -> bool:
        """Check if order has reached a terminal state."""
        return self.resolved
    
    def register_on_filled(self, callback: Callable):
        """Register callback to be called when order is filled."""
        with self._lock:
            self._on_filled_callbacks.append(callback)
    
    def register_on_terminal(self, callback: Callable):
        """Register callback to be called when order reaches terminal state."""
        with self._lock:
            self._on_terminal_callbacks.append(callback)


class OrderStateManager:
    """
    Manages multiple order states.
    
    Central coordination point for the hybrid WS+REST fill detection.
    Both WebSocket events and REST polling update states through this manager.
    """
    
    def __init__(self):
        self._states: Dict[str, OrderState] = {}
        self._lock = Lock()
        
        # Event for signaling state changes
        self._state_changed = asyncio.Event()
    
    def create_state(self, order_id: str, symbol: str) -> OrderState:
        """
        Create and register a new order state.
        
        Args:
            order_id: The order ID
            symbol: Trading symbol
            
        Returns:
            The created OrderState
        """
        with self._lock:
            if order_id in self._states:
                logger.warning(f"[STATE_MANAGER] Order state already exists for {order_id}")
                return self._states[order_id]
            
            state = OrderState(order_id=order_id, symbol=symbol)
            self._states[order_id] = state
            logger.debug(f"[STATE_MANAGER] Created state for order {order_id}")
            return state
    
    def get_state(self, order_id: str) -> Optional[OrderState]:
        """Get the state for an order."""
        with self._lock:
            return self._states.get(order_id)
    
    def update_from_ws(self, order_id: str, status: str, fill_price: Optional[float] = None) -> bool:
        """
        Update order state from WebSocket event.
        
        Per prompt Part 4 (WS Role):
        - Listen for order updates
        - Detect FILLED, CANCELED, REJECTED, EXPIRED
        - On FILLED mark resolved and trigger TP/SL immediately
        - WS only signals state, does not place orders
        
        Args:
            order_id: The order ID
            status: The new status from WS
            fill_price: Optional fill price if available
            
        Returns:
            True if this was the first terminal event
        """
        state = self.get_state(order_id)
        if not state:
            logger.warning(f"[STATE_MANAGER] WS update for unknown order {order_id}")
            return False
        
        result = state.try_update_status(status, fill_price)
        
        if isinstance(result, tuple):
            accepted, callbacks = result
            if accepted:
                logger.info(f"[STATE_MANAGER] WS event accepted for {order_id}: {status}")
                self._state_changed.set()
                
                # Run callbacks
                for callback in callbacks:
                    try:
                        callback()
                    except Exception as e:
                        logger.error(f"[STATE_MANAGER] Callback error: {e}")
                
                return True
        elif result:
            self._state_changed.set()
            return True
        
        return False
    
    def update_from_rest(self, order_id: str, status: str, fill_price: Optional[float] = None) -> bool:
        """
        Update order state from REST polling.
        
        Per prompt Part 5 (REST Fallback):
        - If WS disconnects or no WS event, continue REST polling
        - REST stops when WS reports a terminal state
        - REST can also set terminal state if WS missed it
        
        Args:
            order_id: The order ID
            status: The status from REST query
            fill_price: Optional fill price if available
            
        Returns:
            True if this was the first terminal event
        """
        state = self.get_state(order_id)
        if not state:
            logger.warning(f"[STATE_MANAGER] REST update for unknown order {order_id}")
            return False
        
        # Already resolved by WS - REST stops
        if state.is_terminal():
            logger.debug(f"[STATE_MANAGER] Order {order_id} already resolved, REST poll stopping")
            return False
        
        result = state.try_update_status(status, fill_price)
        
        if isinstance(result, tuple):
            accepted, callbacks = result
            if accepted:
                logger.info(f"[STATE_MANAGER] REST poll accepted for {order_id}: {status}")
                self._state_changed.set()
                
                # Run callbacks
                for callback in callbacks:
                    try:
                        callback()
                    except Exception as e:
                        logger.error(f"[STATE_MANAGER] Callback error: {e}")
                
                return True
        elif result:
            self._state_changed.set()
            return True
        
        return False
    
    async def wait_for_terminal(self, order_id: str, timeout: Optional[float] = None) -> Optional[str]:
        """
        Wait for an order to reach terminal state.
        
        Both WS and REST can resolve this wait.
        
        Args:
            order_id: The order ID to wait for
            timeout: Optional timeout in seconds
            
        Returns:
            Terminal status if reached, None if timeout
        """
        state = self.get_state(order_id)
        if not state:
            logger.error(f"[STATE_MANAGER] Cannot wait for unknown order {order_id}")
            return None
        
        # Already terminal
        if state.is_terminal():
            return state.status
        
        # Wait for state change
        start_time = asyncio.get_event_loop().time()
        
        while True:
            if state.is_terminal():
                return state.status
            
            # Check timeout
            if timeout:
                elapsed = asyncio.get_event_loop().time() - start_time
                if elapsed >= timeout:
                    logger.warning(f"[STATE_MANAGER] Timeout waiting for {order_id}")
                    return None
            
            # Wait for state change signal with timeout
            try:
                wait_time = timeout - elapsed if timeout else 0.5
                await asyncio.wait_for(self._state_changed.wait(), timeout=min(0.5, wait_time))
                self._state_changed.clear()
            except asyncio.TimeoutError:
                pass  # Just loop and check again
    
    def cleanup_order(self, order_id: str):
        """Remove an order from tracking."""
        with self._lock:
            if order_id in self._states:
                del self._states[order_id]
                logger.debug(f"[STATE_MANAGER] Cleaned up order {order_id}")
    
    def get_active_orders(self) -> list:
        """Get list of order IDs that are not yet terminal."""
        with self._lock:
            return [oid for oid, state in self._states.items() if not state.is_terminal()]
    
    def get_orders_by_symbol(self, symbol: str) -> list:
        """Get all orders for a symbol."""
        with self._lock:
            return [oid for oid, state in self._states.items() if state.symbol == symbol]


# Singleton instance for global access
_state_manager: Optional[OrderStateManager] = None


def get_state_manager() -> OrderStateManager:
    """Get the global state manager instance."""
    global _state_manager
    if _state_manager is None:
        _state_manager = OrderStateManager()
    return _state_manager


__all__ = [
    'OrderState',
    'OrderStateManager', 
    'get_state_manager',
    'TERMINAL_STATUSES',
    'FILLED_STATUS',
]
