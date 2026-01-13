"""
Order state manager for Wolf Trading Bot v10.0.
Implements shared state machine for hybrid WebSocket + REST fill detection.

CRITICAL v4.4/v10.0 REQUIREMENTS:
- WS is the PRIMARY feed for speed
- REST is the fallback
- Both feed the same state machine
- First terminal event wins
- Ensure no duplicate TP/SL placements

State Machine:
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
"""

import asyncio
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Dict, Set
from enum import Enum


# Terminal order statuses (from BingX API)
TERMINAL_STATUSES = {'FILLED', 'CANCELED', 'REJECTED', 'EXPIRED', 'CANCELLED'}
FILLED_STATUS = 'FILLED'


class OrderEventSource(Enum):
    """Source of order status update."""
    WEBSOCKET = "websocket"
    REST = "rest"
    MANUAL = "manual"


@dataclass
class OrderState:
    """
    Shared state for an order being tracked.
    
    This state is shared between WebSocket and REST sources.
    First terminal event wins.
    """
    order_id: str
    symbol: str
    resolved: bool = False
    status: Optional[str] = None
    fill_price: Optional[float] = None
    fill_qty: Optional[float] = None
    source: Optional[OrderEventSource] = None
    resolved_at: Optional[datetime] = None
    created_at: datetime = field(default_factory=datetime.now)
    
    # TP/SL placement tracking
    tp_sl_placed: bool = False
    tp_order_id: Optional[str] = None
    sl_order_id: Optional[str] = None
    
    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            'order_id': self.order_id,
            'symbol': self.symbol,
            'resolved': self.resolved,
            'status': self.status,
            'fill_price': self.fill_price,
            'fill_qty': self.fill_qty,
            'source': self.source.value if self.source else None,
            'resolved_at': self.resolved_at.isoformat() if self.resolved_at else None,
            'tp_sl_placed': self.tp_sl_placed,
        }


class OrderStateManager:
    """
    Singleton state manager for coordinating WebSocket and REST fill detection.
    
    CRITICAL v4.4/v10.0: This is the central coordinator that ensures:
    - Both WS and REST can update state
    - First terminal event wins
    - No duplicate TP/SL placements
    
    Thread-safe implementation using locks.
    """
    
    _instance: Optional['OrderStateManager'] = None
    _lock = threading.Lock()
    
    def __new__(cls):
        """Singleton pattern."""
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
            return cls._instance
    
    def __init__(self):
        """Initialize the state manager."""
        if self._initialized:
            return
        
        self._states: Dict[str, OrderState] = {}
        self._state_lock = threading.Lock()
        self._waiters: Dict[str, asyncio.Event] = {}
        self._callbacks: Dict[str, list] = {}
        self._initialized = True
    
    def create_state(self, order_id: str, symbol: str) -> OrderState:
        """
        Create a new order state.
        
        Args:
            order_id: BingX order ID
            symbol: Trading symbol
            
        Returns:
            New OrderState instance
        """
        with self._state_lock:
            state = OrderState(
                order_id=order_id,
                symbol=symbol,
            )
            self._states[order_id] = state
            self._waiters[order_id] = asyncio.Event()
            return state
    
    def get_state(self, order_id: str) -> Optional[OrderState]:
        """Get state for an order."""
        with self._state_lock:
            return self._states.get(order_id)
    
    def _update_state(
        self,
        order_id: str,
        status: str,
        source: OrderEventSource,
        fill_price: Optional[float] = None,
        fill_qty: Optional[float] = None,
    ) -> bool:
        """
        Internal method to update order state.
        
        CRITICAL: First terminal event wins. Once resolved, subsequent updates are ignored.
        
        Args:
            order_id: Order ID
            status: New status
            source: Event source (WS or REST)
            fill_price: Optional fill price
            fill_qty: Optional fill quantity
            
        Returns:
            True if update was accepted (first terminal wins), False if already resolved
        """
        with self._state_lock:
            state = self._states.get(order_id)
            if not state:
                return False
            
            # Check if already resolved - subsequent updates are ignored
            if state.resolved:
                return False
            
            # Update status
            state.status = status.upper()
            state.source = source
            
            if fill_price is not None:
                state.fill_price = fill_price
            if fill_qty is not None:
                state.fill_qty = fill_qty
            
            # Check for terminal state
            if state.status in TERMINAL_STATUSES:
                state.resolved = True
                state.resolved_at = datetime.now()
                
                # Signal waiters
                waiter = self._waiters.get(order_id)
                if waiter:
                    # Use call_soon_threadsafe if we're in an async context
                    try:
                        loop = asyncio.get_running_loop()
                        loop.call_soon_threadsafe(waiter.set)
                    except RuntimeError:
                        # No running loop, try direct set
                        waiter.set()
            
            return True
    
    def update_from_ws(
        self,
        order_id: str,
        status: str,
        fill_price: Optional[float] = None,
        fill_qty: Optional[float] = None,
    ) -> bool:
        """
        Update state from WebSocket event.
        
        Args:
            order_id: Order ID
            status: Order status from WS
            fill_price: Fill price if filled
            fill_qty: Filled quantity
            
        Returns:
            True if update accepted, False if already resolved
        """
        return self._update_state(
            order_id=order_id,
            status=status,
            source=OrderEventSource.WEBSOCKET,
            fill_price=fill_price,
            fill_qty=fill_qty,
        )
    
    def update_from_rest(
        self,
        order_id: str,
        status: str,
        fill_price: Optional[float] = None,
        fill_qty: Optional[float] = None,
    ) -> bool:
        """
        Update state from REST API response.
        
        Args:
            order_id: Order ID
            status: Order status from REST
            fill_price: Fill price if filled
            fill_qty: Filled quantity
            
        Returns:
            True if update accepted, False if already resolved
        """
        return self._update_state(
            order_id=order_id,
            status=status,
            source=OrderEventSource.REST,
            fill_price=fill_price,
            fill_qty=fill_qty,
        )
    
    def is_resolved(self, order_id: str) -> bool:
        """Check if order is in terminal state."""
        with self._state_lock:
            state = self._states.get(order_id)
            return state.resolved if state else False
    
    def is_filled(self, order_id: str) -> bool:
        """Check if order is filled."""
        with self._state_lock:
            state = self._states.get(order_id)
            return state and state.resolved and state.status == FILLED_STATUS
    
    def get_fill_price(self, order_id: str) -> Optional[float]:
        """Get fill price for a filled order."""
        with self._state_lock:
            state = self._states.get(order_id)
            if state and state.resolved and state.status == FILLED_STATUS:
                return state.fill_price
            return None
    
    def mark_tp_sl_placed(
        self,
        order_id: str,
        tp_order_id: Optional[str] = None,
        sl_order_id: Optional[str] = None,
    ) -> bool:
        """
        Mark that TP/SL orders have been placed for this order.
        
        CRITICAL: Ensures TP/SL are placed exactly once.
        
        Args:
            order_id: Entry order ID
            tp_order_id: Take profit order ID
            sl_order_id: Stop loss order ID
            
        Returns:
            True if marked successfully, False if already placed
        """
        with self._state_lock:
            state = self._states.get(order_id)
            if not state:
                return False
            
            # Check if already placed
            if state.tp_sl_placed:
                return False
            
            state.tp_sl_placed = True
            state.tp_order_id = tp_order_id
            state.sl_order_id = sl_order_id
            return True
    
    def can_place_tp_sl(self, order_id: str) -> bool:
        """
        Check if TP/SL can be placed for this order.
        
        Returns True only if:
        - Order exists
        - Order is FILLED
        - TP/SL not already placed
        """
        with self._state_lock:
            state = self._states.get(order_id)
            if not state:
                return False
            return (
                state.resolved and
                state.status == FILLED_STATUS and
                not state.tp_sl_placed
            )
    
    async def wait_for_terminal(
        self,
        order_id: str,
        timeout: Optional[float] = None,
    ) -> Optional[str]:
        """
        Wait for order to reach terminal state.
        
        This is used by the trade executor to wait for fill detection
        from either WebSocket or REST.
        
        Args:
            order_id: Order ID to wait for
            timeout: Optional timeout in seconds (None = no timeout)
            
        Returns:
            Final status if resolved, None if timeout or not found
        """
        waiter = self._waiters.get(order_id)
        if not waiter:
            return None
        
        # Check if already resolved
        state = self.get_state(order_id)
        if state and state.resolved:
            return state.status
        
        try:
            if timeout:
                await asyncio.wait_for(waiter.wait(), timeout=timeout)
            else:
                await waiter.wait()
            
            state = self.get_state(order_id)
            return state.status if state else None
            
        except asyncio.TimeoutError:
            return None
    
    def cleanup_state(self, order_id: str):
        """Remove state for an order (cleanup after processing)."""
        with self._state_lock:
            self._states.pop(order_id, None)
            self._waiters.pop(order_id, None)
    
    def get_all_pending(self) -> list:
        """Get all orders that are not yet resolved."""
        with self._state_lock:
            return [
                state.to_dict()
                for state in self._states.values()
                if not state.resolved
            ]
    
    def get_stats(self) -> dict:
        """Get statistics about tracked orders."""
        with self._state_lock:
            total = len(self._states)
            resolved = sum(1 for s in self._states.values() if s.resolved)
            filled = sum(1 for s in self._states.values() if s.status == FILLED_STATUS)
            
            return {
                'total_tracked': total,
                'resolved': resolved,
                'pending': total - resolved,
                'filled': filled,
            }


# Singleton accessor
_state_manager: Optional[OrderStateManager] = None


def get_state_manager() -> OrderStateManager:
    """Get the global OrderStateManager instance."""
    global _state_manager
    if _state_manager is None:
        _state_manager = OrderStateManager()
    return _state_manager


# Export terminal statuses for use by other modules
__all__ = [
    'OrderState',
    'OrderStateManager',
    'OrderEventSource',
    'get_state_manager',
    'TERMINAL_STATUSES',
    'FILLED_STATUS',
]
