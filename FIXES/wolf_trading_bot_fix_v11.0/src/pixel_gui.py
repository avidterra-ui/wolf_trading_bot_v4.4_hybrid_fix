"""
Pixel-style GUI for Wolf Trading Bot v11.0.
Lightweight, interactive, pixel-style terminal GUI with dialog boxes.

v11.0 FEATURES:
- Interactive dialog boxes (pure terminal, no heavy dependencies)
- Extremely lightweight for old/low-spec hardware
- NUMBER-ONLY navigation
- Bot status display
- Exposure display
- Recent trade activity
- Animated loading spinner

CRITICAL: This GUI uses ONLY standard terminal features:
- ANSI escape codes for colors/positioning
- ASCII box drawing characters
- Pure Python (no external GUI libraries)
"""

import sys
import os
import time
import threading
from dataclasses import dataclass
from typing import Optional, List, Dict, Any, Callable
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


# ════════════════════════════════════════════════════════════════════════════
# ANSI ESCAPE CODES - Works on all terminals
# ════════════════════════════════════════════════════════════════════════════

class Colors:
    """ANSI color codes for terminal output."""
    RESET = '\033[0m'
    BOLD = '\033[1m'
    DIM = '\033[2m'
    
    # Foreground colors
    BLACK = '\033[30m'
    RED = '\033[31m'
    GREEN = '\033[32m'
    YELLOW = '\033[33m'
    BLUE = '\033[34m'
    MAGENTA = '\033[35m'
    CYAN = '\033[36m'
    WHITE = '\033[37m'
    
    # Bright foreground colors
    BRIGHT_RED = '\033[91m'
    BRIGHT_GREEN = '\033[92m'
    BRIGHT_YELLOW = '\033[93m'
    BRIGHT_BLUE = '\033[94m'
    BRIGHT_MAGENTA = '\033[95m'
    BRIGHT_CYAN = '\033[96m'
    
    # Background colors
    BG_BLACK = '\033[40m'
    BG_BLUE = '\033[44m'
    BG_CYAN = '\033[46m'


class Term:
    """Terminal control sequences."""
    CLEAR = '\033[2J'
    CLEAR_LINE = '\033[2K'
    HOME = '\033[H'
    HIDE_CURSOR = '\033[?25l'
    SHOW_CURSOR = '\033[?25h'
    
    @staticmethod
    def move_to(row: int, col: int) -> str:
        return f'\033[{row};{col}H'
    
    @staticmethod
    def move_up(n: int = 1) -> str:
        return f'\033[{n}A'


# ════════════════════════════════════════════════════════════════════════════
# BOX DRAWING CHARACTERS (ASCII-compatible)
# ════════════════════════════════════════════════════════════════════════════

class Box:
    """Box drawing characters - lightweight ASCII version."""
    # Double line (for main boxes)
    TL = '╔'
    TR = '╗'
    BL = '╚'
    BR = '╝'
    H = '═'
    V = '║'
    LT = '╠'
    RT = '╣'
    
    # Single line (for inner boxes)
    STL = '┌'
    STR = '┐'
    SBL = '└'
    SBR = '┘'
    SH = '─'
    SV = '│'


# ════════════════════════════════════════════════════════════════════════════
# SPINNER - Animated loading indicator
# ════════════════════════════════════════════════════════════════════════════

SPINNER_FRAMES = ['⣾', '⣽', '⣻', '⢿', '⡿', '⣟', '⣯', '⣷']
SPINNER_ASCII = ['|', '/', '-', '\\']  # Fallback for basic terminals


class PixelSpinner:
    """Lightweight animated spinner."""
    
    def __init__(self, use_unicode: bool = True):
        self.frames = SPINNER_FRAMES if use_unicode else SPINNER_ASCII
        self.frame_idx = 0
        self._running = False
        self._thread = None
        self._message = ""
    
    def start(self, message: str = "Loading..."):
        self._message = message
        self._running = True
        self._thread = threading.Thread(target=self._animate, daemon=True)
        self._thread.start()
    
    def stop(self, final_message: str = None):
        self._running = False
        if self._thread:
            self._thread.join(timeout=0.5)
        sys.stdout.write('\r' + ' ' * 60 + '\r')
        if final_message:
            print(final_message)
    
    def update(self, message: str):
        self._message = message
    
    def _animate(self):
        while self._running:
            frame = self.frames[self.frame_idx % len(self.frames)]
            sys.stdout.write(f'\r{Colors.CYAN}[{frame}]{Colors.RESET} {self._message}')
            sys.stdout.flush()
            self.frame_idx += 1
            time.sleep(0.1)


# ════════════════════════════════════════════════════════════════════════════
# DIALOG BOXES - Lightweight interactive dialogs
# ════════════════════════════════════════════════════════════════════════════

def clear_screen():
    """Clear terminal screen."""
    os.system('cls' if os.name == 'nt' else 'clear')


def draw_box(width: int, height: int, title: str = "", content: List[str] = None) -> str:
    """Draw a simple box with optional title and content."""
    lines = []
    
    # Top border with title
    if title:
        title_str = f" {title} "
        padding = width - len(title_str) - 2
        left_pad = padding // 2
        right_pad = padding - left_pad
        lines.append(f"{Box.TL}{Box.H * left_pad}{title_str}{Box.H * right_pad}{Box.TR}")
    else:
        lines.append(f"{Box.TL}{Box.H * (width - 2)}{Box.TR}")
    
    # Content
    if content:
        for line in content:
            if len(line) > width - 4:
                line = line[:width - 7] + "..."
            padding = width - len(line) - 4
            lines.append(f"{Box.V} {line}{' ' * padding} {Box.V}")
    else:
        for _ in range(height - 2):
            lines.append(f"{Box.V}{' ' * (width - 2)}{Box.V}")
    
    # Bottom border
    lines.append(f"{Box.BL}{Box.H * (width - 2)}{Box.BR}")
    
    return '\n'.join(lines)


def show_message_box(title: str, message: str, width: int = 50):
    """Display a simple message box."""
    # Wrap message into lines
    words = message.split()
    lines = []
    current_line = ""
    
    for word in words:
        if len(current_line) + len(word) + 1 <= width - 6:
            current_line += (" " if current_line else "") + word
        else:
            if current_line:
                lines.append(current_line)
            current_line = word
    if current_line:
        lines.append(current_line)
    
    lines.append("")
    lines.append("Press ENTER to continue...")
    
    print(f"\n{Colors.CYAN}{draw_box(width, len(lines) + 2, title, lines)}{Colors.RESET}")
    input()


def show_input_dialog(title: str, prompt: str, default: str = "", width: int = 50) -> str:
    """Display an input dialog and return user input."""
    lines = [prompt, "", f"Default: {default}", ""]
    
    print(f"\n{Colors.YELLOW}{draw_box(width, len(lines) + 2, title, lines)}{Colors.RESET}")
    
    result = input(f"{Colors.GREEN}> {Colors.RESET}")
    return result if result else default


def show_menu_dialog(title: str, options: List[str], width: int = 60) -> int:
    """Display a menu dialog and return selected index (1-based)."""
    lines = []
    for i, opt in enumerate(options, 1):
        lines.append(f"  {i}) {opt}")
    lines.append("")
    lines.append("Enter number (0 to cancel):")
    
    print(f"\n{Colors.BRIGHT_CYAN}{draw_box(width, len(lines) + 2, title, lines)}{Colors.RESET}")
    
    while True:
        try:
            result = input(f"{Colors.GREEN}> {Colors.RESET}")
            choice = int(result)
            if 0 <= choice <= len(options):
                return choice
            print(f"{Colors.RED}Invalid choice. Enter 0-{len(options)}{Colors.RESET}")
        except ValueError:
            print(f"{Colors.RED}Please enter a number{Colors.RESET}")


def show_confirm_dialog(title: str, message: str, width: int = 50) -> bool:
    """Display a yes/no confirmation dialog."""
    lines = [message, "", "1) Yes", "2) No"]
    
    print(f"\n{Colors.YELLOW}{draw_box(width, len(lines) + 2, title, lines)}{Colors.RESET}")
    
    while True:
        try:
            result = input(f"{Colors.GREEN}> {Colors.RESET}")
            choice = int(result)
            if choice == 1:
                return True
            elif choice == 2:
                return False
            print(f"{Colors.RED}Enter 1 for Yes or 2 for No{Colors.RESET}")
        except ValueError:
            print(f"{Colors.RED}Please enter 1 or 2{Colors.RESET}")


# ════════════════════════════════════════════════════════════════════════════
# TRADE ACTIVITY TRACKING
# ════════════════════════════════════════════════════════════════════════════

@dataclass
class TradeActivity:
    """Recent trade activity entry."""
    timestamp: str
    symbol: str
    direction: str
    entry_price: float
    status: str
    
    def to_display_str(self) -> str:
        icon = {'executed': '✓', 'pending': '◌', 'failed': '✗', 'skipped': '○'}.get(self.status.lower(), '?')
        dir_icon = '▲' if self.direction.upper() == 'LONG' else '▼'
        return f"{self.timestamp} {icon} {self.symbol} {dir_icon} @ {self.entry_price:.6f}"


# ════════════════════════════════════════════════════════════════════════════
# MAIN PIXEL GUI CLASS
# ════════════════════════════════════════════════════════════════════════════

class PixelGUI:
    """
    Lightweight pixel-style GUI for Wolf Trading Bot.
    
    v11.0: Interactive with dialog boxes, extremely lightweight.
    Works on old/low-spec hardware with basic terminal support.
    """
    
    def __init__(self, width: int = 70):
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
        
        # Spinner
        self._spinner = PixelSpinner()
    
    def update_exposure(self, margin_usdt: float, leverage: int):
        """Update exposure display."""
        self.margin_usdt = margin_usdt
        self.leverage = leverage
        self.exposure_usdt = margin_usdt * leverage
    
    def add_trade_activity(self, symbol: str, direction: str, entry_price: float, status: str):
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
        self.status = status
    
    def set_mode(self, mode: BotMode):
        self.mode = mode
    
    def _get_status_icon(self) -> str:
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
        return "🤖 AUTO" if self.mode == BotMode.AUTO else "👤 MANUAL"
    
    def render(self) -> str:
        """Render the complete GUI frame."""
        w = self.width
        lines = []
        
        # Header
        title = " 🐺 WOLF TRADING BOT v11.0 "
        pad = (w - len(title) - 2) // 2
        lines.append(f"{Colors.BRIGHT_CYAN}{Box.TL}{Box.H * pad}{title}{Box.H * (w - pad - len(title) - 2)}{Box.TR}{Colors.RESET}")
        
        # Status line
        status_icon = self._get_status_icon()
        mode_str = self._get_mode_display()
        status_line = f" {status_icon} Status: {self.status.value} │ Mode: {mode_str}"
        lines.append(f"{Colors.CYAN}{Box.V}{status_line}{' ' * (w - len(status_line) - 2)}{Box.V}{Colors.RESET}")
        
        # Channel info
        if self.channel_name:
            conn_str = f" 📡 {self.channel_name}"
            if self.connected_at:
                uptime = datetime.now() - self.connected_at
                mins = int(uptime.total_seconds() // 60)
                secs = int(uptime.total_seconds() % 60)
                conn_str += f" │ Uptime: {mins:02d}:{secs:02d}"
            lines.append(f"{Colors.CYAN}{Box.V}{conn_str}{' ' * (w - len(conn_str) - 2)}{Box.V}{Colors.RESET}")
        
        # Separator
        lines.append(f"{Colors.CYAN}{Box.LT}{Box.H * (w - 2)}{Box.RT}{Colors.RESET}")
        
        # Exposure display
        exp_str = f" Margin: {self.margin_usdt:.2f} USDT │ Leverage: {self.leverage}x │ Exposure: {self.exposure_usdt:.2f} USDT"
        lines.append(f"{Colors.GREEN}{Box.V}{exp_str}{' ' * (w - len(exp_str) - 2)}{Box.V}{Colors.RESET}")
        
        # Separator
        lines.append(f"{Colors.CYAN}{Box.LT}{Box.H * (w - 2)}{Box.RT}{Colors.RESET}")
        
        # Statistics
        stats_str = f" Signals: {self.stats['signals']} │ Executed: {self.stats['executed']} │ Skipped: {self.stats['skipped']} │ Failed: {self.stats['failed']}"
        lines.append(f"{Colors.YELLOW}{Box.V}{stats_str}{' ' * (w - len(stats_str) - 2)}{Box.V}{Colors.RESET}")
        
        # Separator
        lines.append(f"{Colors.CYAN}{Box.LT}{Box.H * (w - 2)}{Box.RT}{Colors.RESET}")
        
        # Recent trades header
        header = " RECENT ACTIVITY "
        hpad = (w - len(header) - 2) // 2
        lines.append(f"{Colors.CYAN}{Box.V}{' ' * hpad}{header}{' ' * (w - hpad - len(header) - 2)}{Box.V}{Colors.RESET}")
        lines.append(f"{Colors.DIM}{Box.V} {Box.SH * (w - 4)} {Box.V}{Colors.RESET}")
        
        # Trade entries
        if self.recent_trades:
            for trade in self.recent_trades[:5]:
                trade_str = f" {trade.to_display_str()}"
                lines.append(f"{Colors.WHITE}{Box.V}{trade_str}{' ' * (w - len(trade_str) - 2)}{Box.V}{Colors.RESET}")
        else:
            no_trades = " No recent trades"
            lines.append(f"{Colors.DIM}{Box.V}{no_trades}{' ' * (w - len(no_trades) - 2)}{Box.V}{Colors.RESET}")
        
        # Bottom border
        lines.append(f"{Colors.BRIGHT_CYAN}{Box.BL}{Box.H * (w - 2)}{Box.BR}{Colors.RESET}")
        
        return '\n'.join(lines)
    
    def display(self):
        """Print the GUI to terminal."""
        print(self.render())
    
    def start_spinner(self, message: str = "Processing..."):
        self._spinner.start(message)
    
    def stop_spinner(self, message: str = None):
        self._spinner.stop(message)


class WebSocketStatusIndicator:
    """WebSocket status indicator with spinner."""
    
    def __init__(self):
        self._spinner = PixelSpinner()
        self._is_running = False
    
    def start(self, message: str = "Connecting..."):
        if not self._is_running:
            self._is_running = True
            self._spinner.start(message)
    
    def update(self, message: str):
        if self._is_running:
            self._spinner.update(message)
    
    def stop(self, final_message: str = None):
        if self._is_running:
            self._is_running = False
            self._spinner.stop(final_message)
    
    def is_running(self) -> bool:
        return self._is_running


def create_pixel_gui(
    margin_usdt: float = 1.0,
    leverage: int = 50,
    mode: BotMode = BotMode.MANUAL,
) -> PixelGUI:
    """Factory function to create a configured PixelGUI."""
    gui = PixelGUI()
    gui.update_exposure(margin_usdt, leverage)
    gui.set_mode(mode)
    return gui


# ════════════════════════════════════════════════════════════════════════════
# DEMO / TEST
# ════════════════════════════════════════════════════════════════════════════

def demo_gui():
    """Demonstrate the pixel GUI and dialogs."""
    clear_screen()
    
    # Show header
    print(f"\n{Colors.BRIGHT_CYAN}{'═' * 60}{Colors.RESET}")
    print(f"{Colors.BRIGHT_CYAN}    WOLF TRADING BOT v11.0 - PIXEL GUI DEMO{Colors.RESET}")
    print(f"{Colors.BRIGHT_CYAN}{'═' * 60}{Colors.RESET}\n")
    
    # Demo message box
    show_message_box("Welcome", "This is a lightweight pixel-style dialog box!")
    
    # Demo menu
    choice = show_menu_dialog("Select Option", [
        "View Status",
        "Test Spinner",
        "Exit Demo"
    ])
    
    if choice == 1:
        gui = create_pixel_gui(margin_usdt=1.0, leverage=50, mode=BotMode.AUTO)
        gui.set_status(BotStatus.MONITORING)
        gui.channel_name = "THE WOLF (CRYPTO)"
        gui.connected_at = datetime.now()
        gui.add_trade_activity("BTC-USDT", "LONG", 45123.50, "executed")
        gui.add_trade_activity("ETH-USDT", "SHORT", 2345.67, "executed")
        gui.stats = {'signals': 15, 'executed': 12, 'skipped': 2, 'failed': 1}
        print()
        gui.display()
    
    elif choice == 2:
        spinner = PixelSpinner()
        spinner.start("Loading...")
        time.sleep(2)
        spinner.stop("Done!")
    
    print(f"\n{Colors.GREEN}Demo complete!{Colors.RESET}")


if __name__ == "__main__":
    demo_gui()
