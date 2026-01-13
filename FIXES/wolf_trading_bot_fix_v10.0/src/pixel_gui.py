"""
Pixel-style GUI for Wolf Trading Bot v9.0.
A lightweight, readable, fast terminal GUI with pixel-style aesthetics.

Features:
- Bot status display
- Current mode (manual / auto)
- Recent trade activity
- Exposure display (margin, leverage, exposure)
- Animated loading spinner
"""

import sys
import time
import threading
from dataclasses import dataclass
from typing import Optional, List, Dict, Any
from datetime import datetime
from enum import Enum


class BotMode(Enum):
    """Bot operating mode."""
    MANUAL = "MANUAL"
    AUTO = "AUTO"


class BotStatus(Enum):
    """Bot status indicators."""
    IDLE = "IDLE"
    CONNECTING = "CONNECTING"
    CONNECTED = "CONNECTED"
    MONITORING = "MONITORING"
    EXECUTING = "EXECUTING"
    ERROR = "ERROR"
    STOPPED = "STOPPED"


# Pixel-style box drawing characters
PIXEL_CHARS = {
    'tl': '╔',  # top-left
    'tr': '╗',  # top-right
    'bl': '╚',  # bottom-left
    'br': '╝',  # bottom-right
    'h': '═',   # horizontal
    'v': '║',   # vertical
    'lt': '╠',  # left-tee
    'rt': '╣',  # right-tee
    'tt': '╦',  # top-tee
    'bt': '╩',  # bottom-tee
    'x': '╬',   # cross
}

# Pixel-style spinner frames
SPINNER_FRAMES = ['⣾', '⣽', '⣻', '⢿', '⡿', '⣟', '⣯', '⣷']
# Alternative spinners for different contexts
SPINNER_DOTS = ['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏']
SPINNER_BLOCKS = ['▖', '▘', '▝', '▗']


@dataclass
class TradeActivity:
    """Recent trade activity entry."""
    timestamp: str
    symbol: str
    direction: str
    entry_price: float
    status: str
    
    def to_display_str(self, width: int = 50) -> str:
        """Format for display."""
        status_icon = {
            'executed': '✓',
            'pending': '◌',
            'failed': '✗',
            'skipped': '○',
        }.get(self.status.lower(), '?')
        
        dir_icon = '▲' if self.direction.upper() == 'LONG' else '▼'
        
        return f"{self.timestamp} {status_icon} {self.symbol} {dir_icon} @ {self.entry_price:.6f}"


class PixelSpinner:
    """
    Animated pixel-style spinner for status indicators.
    
    v9.0 Feature: Replaces repetitive WebSocket log messages
    with a single-line animated loading indicator.
    """
    
    def __init__(self, frames: List[str] = None, message: str = "Loading"):
        self.frames = frames or SPINNER_FRAMES
        self.message = message
        self.current_frame = 0
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
    
    def start(self, message: str = None):
        """Start the spinner animation."""
        if message:
            self.message = message
        self._running = True
        self._thread = threading.Thread(target=self._animate, daemon=True)
        self._thread.start()
    
    def stop(self, final_message: str = None):
        """Stop the spinner and optionally display a final message."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=0.5)
        
        # Clear the line
        sys.stdout.write('\r' + ' ' * 60 + '\r')
        sys.stdout.flush()
        
        if final_message:
            print(f"[INFO] {final_message}")
    
    def update_message(self, message: str):
        """Update the spinner message."""
        with self._lock:
            self.message = message
    
    def _animate(self):
        """Animation loop."""
        while self._running:
            with self._lock:
                frame = self.frames[self.current_frame]
                msg = self.message
            
            sys.stdout.write(f'\r[INFO] {frame} {msg}')
            sys.stdout.flush()
            
            self.current_frame = (self.current_frame + 1) % len(self.frames)
            time.sleep(0.1)


class PixelGUI:
    """
    Pixel-style terminal GUI for Wolf Trading Bot.
    
    Features:
    - Bot status display
    - Current mode (MANUAL / AUTO)
    - Recent trade activity
    - Exposure display (margin, leverage, exposure)
    """
    
    def __init__(self, width: int = 60):
        self.width = width
        self.status = BotStatus.IDLE
        self.mode = BotMode.MANUAL
        self.recent_trades: List[TradeActivity] = []
        self.max_recent = 5
        
        # Exposure display
        self.margin_usdt: float = 0.0
        self.leverage: int = 1
        self.exposure_usdt: float = 0.0
        
        # Connection info
        self.channel_name: str = ""
        self.connected_at: Optional[datetime] = None
        
        # Statistics
        self.stats: Dict[str, int] = {
            'signals': 0,
            'executed': 0,
            'skipped': 0,
            'failed': 0,
        }
        
        # Spinner for status updates
        self._spinner = PixelSpinner()
    
    def _draw_box_top(self, title: str = "") -> str:
        """Draw top border with optional title."""
        c = PIXEL_CHARS
        if title:
            title_part = f" {title} "
            padding = self.width - len(title_part) - 2
            left_pad = padding // 2
            right_pad = padding - left_pad
            return f"{c['tl']}{c['h'] * left_pad}{title_part}{c['h'] * right_pad}{c['tr']}"
        return f"{c['tl']}{c['h'] * (self.width - 2)}{c['tr']}"
    
    def _draw_box_bottom(self) -> str:
        """Draw bottom border."""
        c = PIXEL_CHARS
        return f"{c['bl']}{c['h'] * (self.width - 2)}{c['br']}"
    
    def _draw_separator(self) -> str:
        """Draw horizontal separator."""
        c = PIXEL_CHARS
        return f"{c['lt']}{c['h'] * (self.width - 2)}{c['rt']}"
    
    def _draw_row(self, content: str, align: str = 'left') -> str:
        """Draw a content row within the box."""
        c = PIXEL_CHARS
        inner_width = self.width - 4  # Account for borders and padding
        
        if len(content) > inner_width:
            content = content[:inner_width - 3] + "..."
        
        if align == 'center':
            content = content.center(inner_width)
        elif align == 'right':
            content = content.rjust(inner_width)
        else:
            content = content.ljust(inner_width)
        
        return f"{c['v']} {content} {c['v']}"
    
    def _get_status_icon(self) -> str:
        """Get status icon based on current status."""
        icons = {
            BotStatus.IDLE: '○',
            BotStatus.CONNECTING: '◐',
            BotStatus.CONNECTED: '●',
            BotStatus.MONITORING: '◉',
            BotStatus.EXECUTING: '⚡',
            BotStatus.ERROR: '⊗',
            BotStatus.STOPPED: '■',
        }
        return icons.get(self.status, '?')
    
    def _get_mode_display(self) -> str:
        """Get mode display string with icon."""
        if self.mode == BotMode.AUTO:
            return "🤖 AUTO"
        return "👤 MANUAL"
    
    def update_exposure(self, margin_usdt: float, leverage: int):
        """
        Update exposure display values.
        
        v9.0: Shows Margin, Leverage, and calculated Exposure.
        Example: Margin: 1 USDT | Leverage: 50x | Exposure: 50 USDT
        """
        self.margin_usdt = margin_usdt
        self.leverage = leverage
        self.exposure_usdt = margin_usdt * leverage
    
    def add_trade_activity(
        self,
        symbol: str,
        direction: str,
        entry_price: float,
        status: str,
    ):
        """Add a trade activity entry."""
        activity = TradeActivity(
            timestamp=datetime.now().strftime("%H:%M:%S"),
            symbol=symbol,
            direction=direction,
            entry_price=entry_price,
            status=status,
        )
        self.recent_trades.insert(0, activity)
        self.recent_trades = self.recent_trades[:self.max_recent]
    
    def set_status(self, status: BotStatus):
        """Update bot status."""
        self.status = status
    
    def set_mode(self, mode: BotMode):
        """Update bot mode."""
        self.mode = mode
    
    def render(self) -> str:
        """
        Render the complete GUI frame.
        
        Returns:
            Multi-line string of the GUI display
        """
        lines = []
        
        # Header
        lines.append(self._draw_box_top("🐺 WOLF TRADING BOT v9.0"))
        
        # Status line
        status_icon = self._get_status_icon()
        mode_str = self._get_mode_display()
        status_line = f"{status_icon} Status: {self.status.value} │ Mode: {mode_str}"
        lines.append(self._draw_row(status_line))
        
        # Connection info
        if self.channel_name:
            conn_str = f"📡 {self.channel_name}"
            if self.connected_at:
                uptime = datetime.now() - self.connected_at
                mins = int(uptime.total_seconds() // 60)
                secs = int(uptime.total_seconds() % 60)
                conn_str += f" │ Uptime: {mins:02d}:{secs:02d}"
            lines.append(self._draw_row(conn_str))
        
        lines.append(self._draw_separator())
        
        # Exposure display (v9.0 feature)
        exposure_str = (
            f"Margin: {self.margin_usdt:.2f} USDT │ "
            f"Leverage: {self.leverage}x │ "
            f"Exposure: {self.exposure_usdt:.2f} USDT"
        )
        lines.append(self._draw_row(exposure_str))
        
        lines.append(self._draw_separator())
        
        # Statistics
        stats_str = (
            f"Signals: {self.stats['signals']} │ "
            f"Executed: {self.stats['executed']} │ "
            f"Skipped: {self.stats['skipped']} │ "
            f"Failed: {self.stats['failed']}"
        )
        lines.append(self._draw_row(stats_str))
        
        lines.append(self._draw_separator())
        
        # Recent trades header
        lines.append(self._draw_row("RECENT ACTIVITY", align='center'))
        lines.append(self._draw_row("─" * (self.width - 6)))
        
        # Recent trade entries
        if self.recent_trades:
            for trade in self.recent_trades[:5]:
                lines.append(self._draw_row(trade.to_display_str()))
        else:
            lines.append(self._draw_row("No recent trades", align='center'))
        
        # Footer
        lines.append(self._draw_box_bottom())
        
        return '\n'.join(lines)
    
    def display(self):
        """Print the GUI to terminal."""
        # Clear screen (optional - can be disabled for less flickering)
        # print("\033[2J\033[H", end="")  # Clear screen and move cursor to top
        print(self.render())
    
    def start_spinner(self, message: str = "Processing..."):
        """Start the animated spinner."""
        self._spinner.start(message)
    
    def stop_spinner(self, message: str = None):
        """Stop the spinner and show final message."""
        self._spinner.stop(message)
    
    def update_spinner_message(self, message: str):
        """Update spinner message without stopping."""
        self._spinner.update_message(message)


class WebSocketStatusIndicator:
    """
    v9.0: Replaces repetitive WebSocket log messages with 
    a single-line animated status indicator.
    
    Usage:
        indicator = WebSocketStatusIndicator()
        indicator.start("Connecting to WebSocket...")
        # ... connection happens ...
        indicator.stop("WebSocket connected!")
    """
    
    def __init__(self):
        self._spinner = PixelSpinner(frames=SPINNER_DOTS)
        self._is_running = False
    
    def start(self, message: str = "Connecting..."):
        """Start the WebSocket status indicator."""
        if not self._is_running:
            self._is_running = True
            self._spinner.start(message)
    
    def update(self, message: str):
        """Update the status message."""
        if self._is_running:
            self._spinner.update_message(message)
    
    def stop(self, final_message: str = None):
        """Stop the indicator and show final status."""
        if self._is_running:
            self._is_running = False
            self._spinner.stop(final_message)
    
    def is_running(self) -> bool:
        """Check if indicator is active."""
        return self._is_running


def create_pixel_gui(
    margin_usdt: float = 1.0,
    leverage: int = 50,
    mode: BotMode = BotMode.MANUAL,
) -> PixelGUI:
    """
    Factory function to create a configured PixelGUI.
    
    Args:
        margin_usdt: Initial margin amount
        leverage: Initial leverage
        mode: Initial bot mode
        
    Returns:
        Configured PixelGUI instance
    """
    gui = PixelGUI()
    gui.update_exposure(margin_usdt, leverage)
    gui.set_mode(mode)
    return gui


# Demo function for testing
def demo_gui():
    """Demonstrate the pixel GUI."""
    gui = create_pixel_gui(margin_usdt=1.0, leverage=50, mode=BotMode.AUTO)
    gui.set_status(BotStatus.MONITORING)
    gui.channel_name = "THE WOLF (CRYPTO)"
    gui.connected_at = datetime.now()
    
    # Add some sample trades
    gui.add_trade_activity("BTC-USDT", "LONG", 45123.50, "executed")
    gui.add_trade_activity("ETH-USDT", "SHORT", 2345.67, "executed")
    gui.add_trade_activity("4-USDT", "LONG", 0.02340, "pending")
    
    gui.stats = {'signals': 15, 'executed': 12, 'skipped': 2, 'failed': 1}
    
    gui.display()


if __name__ == "__main__":
    demo_gui()
