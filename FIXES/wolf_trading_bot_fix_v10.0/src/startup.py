"""
Startup module for Wolf Trading Bot v10.0.
Provides interactive NUMBER-ONLY configuration interface and GUI integration.

CRITICAL v10.0 FEATURES:
- Pixel-style GUI display during startup
- NUMBER-ONLY interface for all inputs (no free-text)
- Auto-trade toggle option
- Settings persistence via settings.json
- Clear status display
"""

import os
import sys
import asyncio
from pathlib import Path
from typing import Optional
from datetime import datetime

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.prompt import Prompt, IntPrompt, Confirm
from rich import print as rprint

from .models import RuntimeConfig, BotSettings, TPSLMode
from .pixel_gui import PixelGUI, BotMode, BotStatus, create_pixel_gui

console = Console()

# Settings file path
SETTINGS_FILE = "settings.json"


def clear_screen():
    """Clear the terminal screen."""
    os.system('cls' if os.name == 'nt' else 'clear')


def display_header():
    """Display the bot header with pixel-style ASCII art."""
    header = """
╔══════════════════════════════════════════════════════════════════════╗
║                                                                      ║
║   🐺 WOLF TRADING BOT v10.0 - TELEGRAM TO BINGX AUTO-TRADER 🐺      ║
║                                                                      ║
║   ▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓    ║
║                                                                      ║
║   Features:                                                          ║
║   • TRIGGER_LIMIT orders only (safer execution)                      ║
║   • Hybrid WebSocket + REST fill detection                           ║
║   • Auto-trade mode with immediate execution                         ║
║   • Pixel-style GUI with real-time status                            ║
║   • Entry price precision preserved (no more truncation!)            ║
║   • Correct futures position sizing: qty = (margin × leverage) / price║
║                                                                      ║
╚══════════════════════════════════════════════════════════════════════╝
"""
    console.print(header, style="cyan")


def display_settings(settings: BotSettings, show_header: bool = True):
    """Display current settings in a formatted table."""
    if show_header:
        display_header()
    
    table = Table(title="📊 Current Settings", show_header=True, header_style="bold magenta")
    table.add_column("Setting", style="cyan", no_wrap=True)
    table.add_column("Value", style="green")
    table.add_column("Description", style="dim")
    
    # Core settings
    table.add_row("1. Leverage", f"{settings.leverage}x", "Trading leverage multiplier")
    table.add_row("2. Position Size", f"{settings.position_size_usdt} USDT", "Margin per trade")
    table.add_row("3. TP %", f"{settings.tp_percent}%", "Take profit percentage (without leverage)")
    table.add_row("4. SL %", f"{settings.sl_percent}%", "Stop loss percentage (without leverage)")
    table.add_row("5. Dry Run", "✅ ON" if settings.dry_run else "❌ OFF", "Test mode without real trades")
    
    # Auto-trade settings (v9.0/v10.0)
    auto_status = "🤖 AUTO" if settings.auto_trade_enabled else "👤 MANUAL"
    table.add_row("6. Trade Mode", auto_status, "Auto-execute or manual confirmation")
    
    # Signal filters
    table.add_row("7. VIP Signals", "✅" if settings.enable_vip_signals else "❌", "Trade VIP signals")
    table.add_row("8. FREE Signals", "✅" if settings.enable_free_signals else "❌", "Trade FREE signals")
    
    # Advanced settings
    table.add_row("9. Max Trades/Day", str(settings.max_trades_per_day), "Daily trade limit")
    table.add_row("10. Price Tolerance", f"{settings.price_tolerance_percent * 100:.1f}%", "Max price deviation allowed")
    
    console.print(table)
    
    # Display calculated exposure
    exposure = settings.position_size_usdt * settings.leverage
    console.print(f"\n💰 [bold]Calculated Exposure:[/bold] {settings.position_size_usdt} USDT × {settings.leverage}x = [green]{exposure:.2f} USDT[/green]")


def get_numeric_input(prompt: str, default: int, min_val: int = 0, max_val: int = 999999) -> int:
    """
    Get numeric input from user (NUMBER-ONLY interface).
    
    Per prompt Section 13: Input must be numeric only.
    """
    while True:
        try:
            value = IntPrompt.ask(prompt, default=default)
            if min_val <= value <= max_val:
                return value
            console.print(f"[red]Value must be between {min_val} and {max_val}[/red]")
        except Exception:
            console.print("[red]Please enter a valid number[/red]")


def get_float_input(prompt: str, default: float, min_val: float = 0.0, max_val: float = 999999.0) -> float:
    """Get float input from user (NUMBER-ONLY interface)."""
    while True:
        try:
            value_str = Prompt.ask(prompt, default=str(default))
            value = float(value_str)
            if min_val <= value <= max_val:
                return value
            console.print(f"[red]Value must be between {min_val} and {max_val}[/red]")
        except Exception:
            console.print("[red]Please enter a valid number[/red]")


def modify_settings(settings: BotSettings) -> BotSettings:
    """
    Modify settings interactively.
    
    NUMBER-ONLY interface per prompt Section 13.
    """
    console.print("\n[bold cyan]═══ MODIFY SETTINGS ═══[/bold cyan]\n")
    console.print("Enter setting number to modify (0 to finish):\n")
    
    while True:
        choice = get_numeric_input("Setting number (0 to finish)", 0, 0, 10)
        
        if choice == 0:
            break
        elif choice == 1:
            settings.leverage = get_numeric_input("Leverage (1-200)", settings.leverage, 1, 200)
        elif choice == 2:
            settings.position_size_usdt = get_float_input("Position Size (USDT)", settings.position_size_usdt, 0.1, 10000)
        elif choice == 3:
            settings.tp_percent = get_float_input("TP % (without leverage)", settings.tp_percent, 0.1, 100)
        elif choice == 4:
            settings.sl_percent = get_float_input("SL % (without leverage)", settings.sl_percent, 0.1, 100)
        elif choice == 5:
            dry_run_val = get_numeric_input("Dry Run (1=ON, 0=OFF)", 1 if settings.dry_run else 0, 0, 1)
            settings.dry_run = dry_run_val == 1
        elif choice == 6:
            auto_val = get_numeric_input("Trade Mode (1=AUTO, 0=MANUAL)", 1 if settings.auto_trade_enabled else 0, 0, 1)
            settings.auto_trade_enabled = auto_val == 1
        elif choice == 7:
            vip_val = get_numeric_input("VIP Signals (1=ON, 0=OFF)", 1 if settings.enable_vip_signals else 0, 0, 1)
            settings.enable_vip_signals = vip_val == 1
        elif choice == 8:
            free_val = get_numeric_input("FREE Signals (1=ON, 0=OFF)", 1 if settings.enable_free_signals else 0, 0, 1)
            settings.enable_free_signals = free_val == 1
        elif choice == 9:
            settings.max_trades_per_day = get_numeric_input("Max Trades/Day", settings.max_trades_per_day, 1, 100)
        elif choice == 10:
            tolerance_pct = get_float_input("Price Tolerance %", settings.price_tolerance_percent * 100, 0.1, 50)
            settings.price_tolerance_percent = tolerance_pct / 100
        else:
            console.print("[red]Invalid option[/red]")
        
        # Show updated settings
        clear_screen()
        display_settings(settings)
    
    return settings


async def interactive_startup() -> RuntimeConfig:
    """
    Interactive startup configuration.
    
    CRITICAL v10.0: Integrated with pixel GUI and NUMBER-ONLY interface.
    
    Boot Flow per prompt Section 13:
    1. Load settings.json if present
    2. Display settings clearly
    3. Prompt user:
       - 1) Continue with these settings
       - 2) Modify settings
       - 3) Reset to defaults
    
    Returns:
        RuntimeConfig from the configured settings
    """
    clear_screen()
    
    # Load settings
    settings = BotSettings.load(SETTINGS_FILE)
    
    # Display header and settings
    display_settings(settings)
    
    # Show options
    console.print("\n[bold yellow]═══ STARTUP OPTIONS ═══[/bold yellow]")
    console.print("1) Continue with these settings")
    console.print("2) Modify settings")
    console.print("3) Reset to defaults")
    console.print("")
    
    choice = get_numeric_input("Enter choice (1-3)", 1, 1, 3)
    
    if choice == 1:
        # Continue with current settings
        console.print("\n[green]✓ Using current settings[/green]")
    
    elif choice == 2:
        # Modify settings
        clear_screen()
        display_settings(settings, show_header=False)
        settings = modify_settings(settings)
        settings.save(SETTINGS_FILE)
        console.print("\n[green]✓ Settings saved[/green]")
    
    elif choice == 3:
        # Reset to defaults
        settings = BotSettings()
        settings.save(SETTINGS_FILE)
        console.print("\n[green]✓ Settings reset to defaults[/green]")
        clear_screen()
        display_settings(settings)
    
    # Confirm settings
    console.print("\n[bold cyan]═══ FINAL CONFIGURATION ═══[/bold cyan]")
    exposure = settings.position_size_usdt * settings.leverage
    console.print(f"Margin: {settings.position_size_usdt} USDT")
    console.print(f"Leverage: {settings.leverage}x")
    console.print(f"Exposure: {exposure:.2f} USDT")
    console.print(f"Mode: {'🤖 AUTO' if settings.auto_trade_enabled else '👤 MANUAL'}")
    console.print(f"Dry Run: {'✅ ON' if settings.dry_run else '❌ OFF'}")
    console.print("")
    
    # Convert to RuntimeConfig
    return settings.to_runtime_config()


def display_running_status(config: RuntimeConfig, channel_title: str):
    """
    Display running status with pixel GUI.
    
    v10.0: Shows pixel-style status display during monitoring.
    """
    # Create pixel GUI
    gui = create_pixel_gui(
        margin_usdt=config.position_size_usdt,
        leverage=config.leverage,
        mode=BotMode.MANUAL,  # Will be updated based on settings
    )
    
    gui.set_status(BotStatus.MONITORING)
    gui.channel_name = channel_title
    gui.connected_at = datetime.now()
    
    console.print("\n")
    gui.display()
    
    # Additional status info
    console.print("\n[bold green]══════════════════════════════════════════════════════════════════[/bold green]")
    console.print(f"[green]📡 Monitoring: {channel_title}[/green]")
    console.print(f"[dim]Dry Run: {'✅ ENABLED' if config.dry_run else '❌ DISABLED (LIVE TRADING)'}[/dim]")
    
    if config.dry_run:
        console.print("[yellow]⚠️  Dry run mode - trades will NOT be placed[/yellow]")
    else:
        console.print("[red]🔴 LIVE TRADING MODE - Real orders will be placed![/red]")
    
    console.print("[bold green]══════════════════════════════════════════════════════════════════[/bold green]")
    console.print("\n[dim]Press Ctrl+C to stop[/dim]\n")


def display_signal_received(symbol: str, direction: str, entry_low: float, entry_high: float, auto_mode: bool):
    """Display when a signal is received."""
    console.print(f"\n[bold cyan]═══ SIGNAL RECEIVED ═══[/bold cyan]")
    console.print(f"Symbol: [bold]{symbol}[/bold]")
    console.print(f"Direction: [bold]{direction}[/bold]")
    console.print(f"Entry: [bold]{entry_low:.8f} - {entry_high:.8f}[/bold]")
    
    if auto_mode:
        console.print("[yellow]🤖 AUTO MODE: Executing immediately...[/yellow]")
    else:
        console.print("[dim]👤 MANUAL MODE: Logging signal only[/dim]")


def display_trade_executed(symbol: str, direction: str, entry_price: float, quantity: float, order_id: str):
    """Display when a trade is executed."""
    console.print(f"\n[bold green]═══ TRADE EXECUTED ═══[/bold green]")
    console.print(f"Order ID: [bold]{order_id}[/bold]")
    console.print(f"Symbol: [bold]{symbol}[/bold]")
    console.print(f"Direction: [bold]{direction}[/bold]")
    console.print(f"Entry: [bold]{entry_price:.8f}[/bold]")
    console.print(f"Quantity: [bold]{quantity}[/bold]")


def display_error(message: str):
    """Display error message."""
    console.print(f"\n[bold red]═══ ERROR ═══[/bold red]")
    console.print(f"[red]{message}[/red]")


# For testing the startup module directly
if __name__ == "__main__":
    async def test():
        config = await interactive_startup()
        display_running_status(config, "THE WOLF (CRYPTO)")
        print(f"\nConfig: {config.to_dict()}")
    
    asyncio.run(test())
