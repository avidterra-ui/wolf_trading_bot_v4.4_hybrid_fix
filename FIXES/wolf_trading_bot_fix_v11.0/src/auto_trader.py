"""
Auto-trader module for Wolf Trading Bot v9.0.
Enables automatic trade execution without manual confirmation.

CRITICAL v9.0 FEATURE:
- Auto-trade execution immediately after signal is posted
- Order type: TRIGGER_LIMIT (per v4.4 requirements)
- No manual confirmation when auto_trade_enabled is True
- Integrates without breaking existing workflows
"""

import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Callable, Any

from .models import TradeSignal, RuntimeConfig
from .utils.logging_setup import get_logger

logger = get_logger(__name__)


@dataclass
class AutoTraderConfig:
    """
    Configuration for automatic trade execution.
    
    v9.0: Added auto_trade_enabled flag for immediate execution.
    """
    auto_trade_enabled: bool = False  # When True, executes trades without confirmation
    execution_delay_ms: int = 0  # Optional delay before execution (0 = immediate)
    log_all_signals: bool = True  # Log all incoming signals
    
    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "auto_trade_enabled": self.auto_trade_enabled,
            "execution_delay_ms": self.execution_delay_ms,
            "log_all_signals": self.log_all_signals,
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> "AutoTraderConfig":
        """Create from dictionary."""
        return cls(
            auto_trade_enabled=data.get("auto_trade_enabled", False),
            execution_delay_ms=data.get("execution_delay_ms", 0),
            log_all_signals=data.get("log_all_signals", True),
        )


class AutoTrader:
    """
    Automatic trade executor for Wolf Trading Bot.
    
    v9.0 Feature:
    - When auto_trade_enabled is True, executes TRIGGER_LIMIT orders immediately
    - No manual confirmation required
    - Integrates with existing TradeExecutor
    """
    
    def __init__(
        self,
        config: AutoTraderConfig,
        execute_callback: Optional[Callable[[TradeSignal], Any]] = None,
    ):
        """
        Initialize AutoTrader.
        
        Args:
            config: Auto-trader configuration
            execute_callback: Async callback to execute the trade (should be trade_executor.execute_signal)
        """
        self.config = config
        self.execute_callback = execute_callback
        
        # Statistics
        self.stats = {
            'signals_received': 0,
            'signals_auto_executed': 0,
            'signals_skipped_manual_mode': 0,
            'signals_failed': 0,
        }
        
        # Recent signals for GUI display
        self._recent_signals: list = []
        self._max_recent = 10
    
    async def on_signal(self, signal: TradeSignal) -> Optional[Any]:
        """
        Handle incoming trading signal.
        
        If auto_trade_enabled is True:
            - Executes trade immediately using TRIGGER_LIMIT order
            - No manual confirmation required
        
        If auto_trade_enabled is False:
            - Logs the signal but does not execute
            - Requires manual trade execution
        
        Args:
            signal: Parsed trading signal
            
        Returns:
            OrderDetails if executed, None if skipped
        """
        self.stats['signals_received'] += 1
        
        # Log signal receipt
        timestamp = datetime.now().strftime("%H:%M:%S")
        signal_info = {
            'timestamp': timestamp,
            'symbol': signal.symbol,
            'direction': signal.direction.value,
            'entry_low': signal.entry_price_low,
            'entry_high': signal.entry_price_high,
            'status': 'pending',
        }
        self._recent_signals.insert(0, signal_info)
        self._recent_signals = self._recent_signals[:self._max_recent]
        
        if self.config.log_all_signals:
            logger.info(f"[AUTO_TRADER] Signal received: {signal.symbol} {signal.direction.value}")
            logger.info(f"[AUTO_TRADER] Entry: {signal.entry_price_low}-{signal.entry_price_high}")
        
        if not self.config.auto_trade_enabled:
            # Manual mode - log and skip
            logger.info("[AUTO_TRADER] Auto-trade DISABLED - Signal logged but NOT executed")
            self.stats['signals_skipped_manual_mode'] += 1
            signal_info['status'] = 'skipped_manual'
            return None
        
        # Auto mode - execute immediately
        logger.info("[AUTO_TRADER] Auto-trade ENABLED - Executing TRIGGER_LIMIT order...")
        
        # Optional delay
        if self.config.execution_delay_ms > 0:
            delay_sec = self.config.execution_delay_ms / 1000
            logger.debug(f"[AUTO_TRADER] Delaying execution by {delay_sec}s")
            await asyncio.sleep(delay_sec)
        
        # Execute trade
        if self.execute_callback:
            try:
                result = await self.execute_callback(signal)
                if result:
                    self.stats['signals_auto_executed'] += 1
                    signal_info['status'] = 'executed'
                    logger.info(f"[AUTO_TRADER] Trade executed successfully: {result.order_id if hasattr(result, 'order_id') else 'OK'}")
                    return result
                else:
                    signal_info['status'] = 'rejected'
                    logger.warning("[AUTO_TRADER] Trade execution returned None (likely rejected by executor)")
                    return None
                    
            except Exception as e:
                self.stats['signals_failed'] += 1
                signal_info['status'] = 'failed'
                logger.error(f"[AUTO_TRADER] Trade execution failed: {e}")
                return None
        else:
            logger.warning("[AUTO_TRADER] No execute_callback configured - cannot execute")
            signal_info['status'] = 'no_callback'
            return None
    
    def get_recent_signals(self) -> list:
        """Get list of recent signals for GUI display."""
        return self._recent_signals.copy()
    
    def get_stats_summary(self) -> str:
        """Get statistics summary."""
        return (
            f"Received: {self.stats['signals_received']} | "
            f"Auto-Executed: {self.stats['signals_auto_executed']} | "
            f"Skipped (Manual): {self.stats['signals_skipped_manual_mode']} | "
            f"Failed: {self.stats['signals_failed']}"
        )
    
    def set_auto_trade_enabled(self, enabled: bool):
        """Enable or disable automatic trade execution."""
        self.config.auto_trade_enabled = enabled
        mode = "ENABLED" if enabled else "DISABLED"
        logger.info(f"[AUTO_TRADER] Auto-trade mode: {mode}")
    
    @property
    def is_auto_mode(self) -> bool:
        """Check if auto-trade mode is enabled."""
        return self.config.auto_trade_enabled
