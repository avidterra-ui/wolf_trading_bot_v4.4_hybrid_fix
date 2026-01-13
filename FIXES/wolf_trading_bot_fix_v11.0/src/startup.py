"""
Startup module for Wolf Trading Bot v11.0.
Interactive NUMBER-ONLY configuration with pixel-style dialog boxes.

v11.0 FEATURES:
- ALL 13+ parameters from v4.4 PLUS new parameters
- Lightweight pixel-style dialogs (no heavy dependencies)
- Pure terminal interface for old/low-spec hardware
- .env-based authentication (credentials loaded from .env only)
- Settings persistence via settings.json

PARAMETERS (17 total):
Original v4.4 (13):
  1. leverage
  2. margin_mode (CROSS)
  3. tp_percent
  4. sl_percent
  5. trigger_offset
  6. limit_offset
  7. position_size_usdt
  8. max_trades_per_day
  9. price_tolerance_percent
  10. dry_run
  11. enable_vip_signals
  12. enable_free_signals
  13. free_tp_sl_mode

Additional (4):
  14. allow_opposite_direction_same_day
  15. max_same_direction_trades_per_day
  16. auto_trade_enabled (v9.0+)
  17. auto_trade_execution_delay_ms (v9.0+)
"""

import os
import sys
from pathlib import Path
from typing import Optional
from datetime import datetime

from .models import RuntimeConfig, BotSettings, TPSLMode
from .pixel_gui import (
    PixelGUI, BotMode, BotStatus, create_pixel_gui,
    Colors, Box, clear_screen, draw_box,
    show_message_box, show_input_dialog, show_menu_dialog, show_confirm_dialog
)

# Settings file path
SETTINGS_FILE = "settings.json"


def display_header():
    """Display the bot header."""
    header = f"""
{Colors.BRIGHT_CYAN}╔══════════════════════════════════════════════════════════════════════╗
║                                                                      ║
║     🐺 WOLF TRADING BOT v11.0 - TELEGRAM TO BINGX AUTO-TRADER 🐺    ║
║                                                                      ║
║     ▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓    ║
║                                                                      ║
╚══════════════════════════════════════════════════════════════════════╝{Colors.RESET}
"""
    print(header)


def format_setting_line(num: int, name: str, value: str, desc: str) -> str:
    """Format a single setting line for display."""
    num_str = f"{num:2d}."
    return f" {Colors.CYAN}{num_str}{Colors.RESET} {name:<28} {Colors.GREEN}{value:<15}{Colors.RESET} {Colors.DIM}{desc}{Colors.RESET}"


def display_all_settings(settings: BotSettings):
    """Display ALL settings (17 parameters) in organized sections."""
    w = 75
    
    print(f"\n{Colors.BRIGHT_CYAN}{Box.TL}{Box.H * (w-2)}{Box.TR}{Colors.RESET}")
    print(f"{Colors.BRIGHT_CYAN}{Box.V}{'📊 CURRENT SETTINGS':^{w-2}}{Box.V}{Colors.RESET}")
    print(f"{Colors.BRIGHT_CYAN}{Box.LT}{Box.H * (w-2)}{Box.RT}{Colors.RESET}")
    
    # SECTION 1: Core Trading Parameters
    print(f"{Colors.YELLOW}{Box.V}{' CORE TRADING':<{w-2}}{Box.V}{Colors.RESET}")
    print(format_setting_line(1, "Leverage", f"{settings.leverage}x", "Trading leverage"))
    print(format_setting_line(2, "Position Size", f"{settings.position_size_usdt} USDT", "Margin per trade"))
    print(format_setting_line(3, "Margin Mode", settings.margin_mode, "CROSS only"))
    print(format_setting_line(4, "TP %", f"{settings.tp_percent}%", "Take profit (no leverage)"))
    print(format_setting_line(5, "SL %", f"{settings.sl_percent}%", "Stop loss (no leverage)"))
    
    print(f"{Colors.CYAN}{Box.LT}{Box.H * (w-2)}{Box.RT}{Colors.RESET}")
    
    # SECTION 2: Order Parameters
    print(f"{Colors.YELLOW}{Box.V}{' ORDER PARAMETERS':<{w-2}}{Box.V}{Colors.RESET}")
    print(format_setting_line(6, "Trigger Offset", f"{settings.trigger_offset:.4f}", "TRIGGER_LIMIT trigger"))
    print(format_setting_line(7, "Limit Offset", f"{settings.limit_offset:.4f}", "TRIGGER_LIMIT limit"))
    print(format_setting_line(8, "Price Tolerance", f"{settings.price_tolerance_percent * 100:.1f}%", "Max price deviation"))
    
    print(f"{Colors.CYAN}{Box.LT}{Box.H * (w-2)}{Box.RT}{Colors.RESET}")
    
    # SECTION 3: Signal Filters
    print(f"{Colors.YELLOW}{Box.V}{' SIGNAL FILTERS':<{w-2}}{Box.V}{Colors.RESET}")
    vip_status = f"{Colors.GREEN}✅ ON{Colors.RESET}" if settings.enable_vip_signals else f"{Colors.RED}❌ OFF{Colors.RESET}"
    free_status = f"{Colors.GREEN}✅ ON{Colors.RESET}" if settings.enable_free_signals else f"{Colors.RED}❌ OFF{Colors.RESET}"
    print(format_setting_line(9, "VIP Signals", "ON" if settings.enable_vip_signals else "OFF", "Trade VIP signals"))
    print(format_setting_line(10, "FREE Signals", "ON" if settings.enable_free_signals else "OFF", "Trade FREE signals"))
    print(format_setting_line(11, "FREE TP/SL Mode", settings.free_tp_sl_mode, "from_signal/manual"))
    
    print(f"{Colors.CYAN}{Box.LT}{Box.H * (w-2)}{Box.RT}{Colors.RESET}")
    
    # SECTION 4: Trade Limits
    print(f"{Colors.YELLOW}{Box.V}{' TRADE LIMITS':<{w-2}}{Box.V}{Colors.RESET}")
    print(format_setting_line(12, "Max Trades/Day", str(settings.max_trades_per_day), "Daily trade limit"))
    print(format_setting_line(13, "Max Same Dir/Day", str(settings.max_same_direction_trades_per_day), "Same direction limit"))
    opposite_status = "ON" if settings.allow_opposite_direction_same_day else "OFF"
    print(format_setting_line(14, "Allow Opposite", opposite_status, "Opposite dir same day"))
    
    print(f"{Colors.CYAN}{Box.LT}{Box.H * (w-2)}{Box.RT}{Colors.RESET}")
    
    # SECTION 5: Execution Mode
    print(f"{Colors.YELLOW}{Box.V}{' EXECUTION MODE':<{w-2}}{Box.V}{Colors.RESET}")
    dry_status = f"{Colors.GREEN}✅ ON (SAFE){Colors.RESET}" if settings.dry_run else f"{Colors.RED}❌ OFF (LIVE){Colors.RESET}"
    print(format_setting_line(15, "Dry Run", "ON" if settings.dry_run else "OFF", "Test mode"))
    auto_status = "AUTO 🤖" if settings.auto_trade_enabled else "MANUAL 👤"
    print(format_setting_line(16, "Trade Mode", auto_status, "Auto/Manual execution"))
    print(format_setting_line(17, "Auto Delay", f"{settings.auto_trade_execution_delay_ms}ms", "Delay before auto-trade"))
    
    print(f"{Colors.BRIGHT_CYAN}{Box.BL}{Box.H * (w-2)}{Box.BR}{Colors.RESET}")
    
    # Show calculated exposure
    exposure = settings.position_size_usdt * settings.leverage
    print(f"\n{Colors.GREEN}💰 Calculated Exposure: {settings.position_size_usdt} USDT × {settings.leverage}x = {exposure:.2f} USDT{Colors.RESET}")


def get_numeric_input(prompt: str, default: int, min_val: int = 0, max_val: int = 999999) -> int:
    """Get numeric input (NUMBER-ONLY interface)."""
    while True:
        try:
            value_str = input(f"{Colors.CYAN}{prompt} [{default}]: {Colors.RESET}")
            if not value_str:
                return default
            value = int(value_str)
            if min_val <= value <= max_val:
                return value
            print(f"{Colors.RED}Value must be between {min_val} and {max_val}{Colors.RESET}")
        except ValueError:
            print(f"{Colors.RED}Please enter a valid number{Colors.RESET}")


def get_float_input(prompt: str, default: float, min_val: float = 0.0, max_val: float = 999999.0) -> float:
    """Get float input (NUMBER-ONLY interface)."""
    while True:
        try:
            value_str = input(f"{Colors.CYAN}{prompt} [{default}]: {Colors.RESET}")
            if not value_str:
                return default
            value = float(value_str)
            if min_val <= value <= max_val:
                return value
            print(f"{Colors.RED}Value must be between {min_val} and {max_val}{Colors.RESET}")
        except ValueError:
            print(f"{Colors.RED}Please enter a valid number{Colors.RESET}")


def modify_settings_dialog(settings: BotSettings) -> BotSettings:
    """
    Interactive dialog to modify ALL settings.
    
    NUMBER-ONLY interface - no free-text input.
    """
    while True:
        clear_screen()
        display_header()
        display_all_settings(settings)
        
        print(f"\n{Colors.YELLOW}Enter setting number to modify (0 to finish):{Colors.RESET}")
        choice = get_numeric_input("Setting", 0, 0, 17)
        
        if choice == 0:
            break
        
        # CORE TRADING (1-5)
        elif choice == 1:
            settings.leverage = get_numeric_input("Leverage (1-200)", settings.leverage, 1, 200)
        elif choice == 2:
            settings.position_size_usdt = get_float_input("Position Size USDT", settings.position_size_usdt, 0.1, 100000)
        elif choice == 3:
            print(f"{Colors.DIM}Margin mode is fixed to CROSS{Colors.RESET}")
        elif choice == 4:
            settings.tp_percent = get_float_input("TP % (without leverage)", settings.tp_percent, 0.1, 1000)
        elif choice == 5:
            settings.sl_percent = get_float_input("SL % (without leverage)", settings.sl_percent, 0.1, 100)
        
        # ORDER PARAMETERS (6-8)
        elif choice == 6:
            settings.trigger_offset = get_float_input("Trigger Offset", settings.trigger_offset, 0.0001, 0.1)
        elif choice == 7:
            settings.limit_offset = get_float_input("Limit Offset", settings.limit_offset, 0.0001, 0.1)
        elif choice == 8:
            pct = get_float_input("Price Tolerance %", settings.price_tolerance_percent * 100, 0.1, 50)
            settings.price_tolerance_percent = pct / 100
        
        # SIGNAL FILTERS (9-11)
        elif choice == 9:
            val = get_numeric_input("VIP Signals (1=ON, 0=OFF)", 1 if settings.enable_vip_signals else 0, 0, 1)
            settings.enable_vip_signals = val == 1
        elif choice == 10:
            val = get_numeric_input("FREE Signals (1=ON, 0=OFF)", 1 if settings.enable_free_signals else 0, 0, 1)
            settings.enable_free_signals = val == 1
        elif choice == 11:
            print(f"{Colors.DIM}1) from_signal  2) manual{Colors.RESET}")
            val = get_numeric_input("FREE TP/SL Mode (1 or 2)", 1 if settings.free_tp_sl_mode == "from_signal" else 2, 1, 2)
            settings.free_tp_sl_mode = "from_signal" if val == 1 else "manual"
        
        # TRADE LIMITS (12-14)
        elif choice == 12:
            settings.max_trades_per_day = get_numeric_input("Max Trades/Day", settings.max_trades_per_day, 1, 100)
        elif choice == 13:
            settings.max_same_direction_trades_per_day = get_numeric_input("Max Same Dir/Day", settings.max_same_direction_trades_per_day, 1, 100)
        elif choice == 14:
            val = get_numeric_input("Allow Opposite Dir (1=ON, 0=OFF)", 1 if settings.allow_opposite_direction_same_day else 0, 0, 1)
            settings.allow_opposite_direction_same_day = val == 1
        
        # EXECUTION MODE (15-17)
        elif choice == 15:
            val = get_numeric_input("Dry Run (1=ON, 0=OFF)", 1 if settings.dry_run else 0, 0, 1)
            settings.dry_run = val == 1
            if not settings.dry_run:
                print(f"{Colors.RED}⚠️  WARNING: Dry run disabled! Real trades will be placed!{Colors.RESET}")
                confirm = get_numeric_input("Confirm LIVE mode (1=Yes, 0=No)", 0, 0, 1)
                if confirm != 1:
                    settings.dry_run = True
        elif choice == 16:
            val = get_numeric_input("Trade Mode (1=AUTO, 0=MANUAL)", 1 if settings.auto_trade_enabled else 0, 0, 1)
            settings.auto_trade_enabled = val == 1
        elif choice == 17:
            settings.auto_trade_execution_delay_ms = get_numeric_input("Auto Delay (ms)", settings.auto_trade_execution_delay_ms, 0, 60000)
        
        else:
            print(f"{Colors.RED}Invalid option{Colors.RESET}")
    
    return settings


async def interactive_startup() -> RuntimeConfig:
    """
    Interactive startup configuration with pixel-style dialogs.
    
    v11.0: All 17 parameters, .env authentication, lightweight dialogs.
    
    Boot Flow:
    1. Load settings.json if present
    2. Display ALL settings clearly
    3. Prompt user:
       - 1) Continue with these settings
       - 2) Modify settings
       - 3) Reset to defaults
    
    Returns:
        RuntimeConfig from the configured settings
    """
    clear_screen()
    display_header()
    
    # Load settings
    settings = BotSettings.load(SETTINGS_FILE)
    
    # Display all settings
    display_all_settings(settings)
    
    # Show startup menu
    print(f"\n{Colors.YELLOW}{'═' * 50}{Colors.RESET}")
    print(f"{Colors.YELLOW}  STARTUP OPTIONS{Colors.RESET}")
    print(f"{Colors.YELLOW}{'═' * 50}{Colors.RESET}")
    print(f"  {Colors.CYAN}1){Colors.RESET} Continue with these settings")
    print(f"  {Colors.CYAN}2){Colors.RESET} Modify settings")
    print(f"  {Colors.CYAN}3){Colors.RESET} Reset to defaults")
    print()
    
    choice = get_numeric_input("Enter choice (1-3)", 1, 1, 3)
    
    if choice == 1:
        print(f"\n{Colors.GREEN}✓ Using current settings{Colors.RESET}")
    
    elif choice == 2:
        settings = modify_settings_dialog(settings)
        settings.save(SETTINGS_FILE)
        print(f"\n{Colors.GREEN}✓ Settings saved to {SETTINGS_FILE}{Colors.RESET}")
    
    elif choice == 3:
        if show_confirm_dialog("Reset Settings", "Reset ALL settings to defaults?"):
            settings = BotSettings()
            settings.save(SETTINGS_FILE)
            print(f"\n{Colors.GREEN}✓ Settings reset to defaults{Colors.RESET}")
        else:
            print(f"\n{Colors.YELLOW}Reset cancelled{Colors.RESET}")
    
    # Final summary
    print(f"\n{Colors.CYAN}{'═' * 50}{Colors.RESET}")
    print(f"{Colors.CYAN}  FINAL CONFIGURATION{Colors.RESET}")
    print(f"{Colors.CYAN}{'═' * 50}{Colors.RESET}")
    exposure = settings.position_size_usdt * settings.leverage
    print(f"  Margin: {Colors.GREEN}{settings.position_size_usdt} USDT{Colors.RESET}")
    print(f"  Leverage: {Colors.GREEN}{settings.leverage}x{Colors.RESET}")
    print(f"  Exposure: {Colors.GREEN}{exposure:.2f} USDT{Colors.RESET}")
    print(f"  Mode: {Colors.GREEN}{'🤖 AUTO' if settings.auto_trade_enabled else '👤 MANUAL'}{Colors.RESET}")
    print(f"  Dry Run: {Colors.GREEN if settings.dry_run else Colors.RED}{'✅ ON (SAFE)' if settings.dry_run else '❌ OFF (LIVE)'}{Colors.RESET}")
    print()
    
    # Convert to RuntimeConfig
    return settings.to_runtime_config()


def display_running_status(config: RuntimeConfig, channel_title: str):
    """Display running status with pixel GUI."""
    gui = create_pixel_gui(
        margin_usdt=config.position_size_usdt,
        leverage=config.leverage,
        mode=BotMode.MANUAL,
    )
    
    gui.set_status(BotStatus.MONITORING)
    gui.channel_name = channel_title
    gui.connected_at = datetime.now()
    
    print("\n")
    gui.display()
    
    print(f"\n{Colors.GREEN}{'═' * 70}{Colors.RESET}")
    print(f"{Colors.GREEN}  📡 Monitoring: {channel_title}{Colors.RESET}")
    
    if config.dry_run:
        print(f"{Colors.YELLOW}  ⚠️  DRY RUN MODE - Trades will NOT be placed{Colors.RESET}")
    else:
        print(f"{Colors.RED}  🔴 LIVE TRADING MODE - Real orders will be placed!{Colors.RESET}")
    
    print(f"{Colors.GREEN}{'═' * 70}{Colors.RESET}")
    print(f"\n{Colors.DIM}Press Ctrl+C to stop{Colors.RESET}\n")


def display_signal_received(symbol: str, direction: str, entry_low: float, entry_high: float, auto_mode: bool):
    """Display when a signal is received."""
    print(f"\n{Colors.BRIGHT_CYAN}╔{'═' * 48}╗{Colors.RESET}")
    print(f"{Colors.BRIGHT_CYAN}║{'SIGNAL RECEIVED':^48}║{Colors.RESET}")
    print(f"{Colors.BRIGHT_CYAN}╠{'═' * 48}╣{Colors.RESET}")
    print(f"{Colors.CYAN}║  Symbol:    {Colors.WHITE}{symbol:<34}{Colors.CYAN}║{Colors.RESET}")
    print(f"{Colors.CYAN}║  Direction: {Colors.WHITE}{direction:<34}{Colors.CYAN}║{Colors.RESET}")
    print(f"{Colors.CYAN}║  Entry:     {Colors.WHITE}{entry_low:.8f} - {entry_high:.8f}{' ' * (34 - 21)}{Colors.CYAN}║{Colors.RESET}")
    
    if auto_mode:
        print(f"{Colors.YELLOW}║  🤖 AUTO MODE: Executing immediately...{' ' * 7}║{Colors.RESET}")
    else:
        print(f"{Colors.DIM}║  👤 MANUAL MODE: Signal logged{' ' * 16}║{Colors.RESET}")
    
    print(f"{Colors.BRIGHT_CYAN}╚{'═' * 48}╝{Colors.RESET}")


def display_trade_executed(symbol: str, direction: str, entry_price: float, quantity: float, order_id: str):
    """Display when a trade is executed."""
    print(f"\n{Colors.GREEN}╔{'═' * 48}╗{Colors.RESET}")
    print(f"{Colors.GREEN}║{'TRADE EXECUTED':^48}║{Colors.RESET}")
    print(f"{Colors.GREEN}╠{'═' * 48}╣{Colors.RESET}")
    print(f"{Colors.GREEN}║  Order ID:  {Colors.WHITE}{order_id[:30]:<34}{Colors.GREEN}║{Colors.RESET}")
    print(f"{Colors.GREEN}║  Symbol:    {Colors.WHITE}{symbol:<34}{Colors.GREEN}║{Colors.RESET}")
    print(f"{Colors.GREEN}║  Direction: {Colors.WHITE}{direction:<34}{Colors.GREEN}║{Colors.RESET}")
    print(f"{Colors.GREEN}║  Entry:     {Colors.WHITE}{entry_price:.8f}{' ' * 22}{Colors.GREEN}║{Colors.RESET}")
    print(f"{Colors.GREEN}║  Quantity:  {Colors.WHITE}{quantity:<34}{Colors.GREEN}║{Colors.RESET}")
    print(f"{Colors.GREEN}╚{'═' * 48}╝{Colors.RESET}")


def display_error(message: str):
    """Display error message."""
    print(f"\n{Colors.RED}╔{'═' * 48}╗{Colors.RESET}")
    print(f"{Colors.RED}║{'ERROR':^48}║{Colors.RESET}")
    print(f"{Colors.RED}╠{'═' * 48}╣{Colors.RESET}")
    # Wrap message
    words = message.split()
    line = ""
    for word in words:
        if len(line) + len(word) + 1 <= 44:
            line += (" " if line else "") + word
        else:
            print(f"{Colors.RED}║  {line:<44}║{Colors.RESET}")
            line = word
    if line:
        print(f"{Colors.RED}║  {line:<44}║{Colors.RESET}")
    print(f"{Colors.RED}╚{'═' * 48}╝{Colors.RESET}")


# For testing
if __name__ == "__main__":
    import asyncio
    
    async def test():
        config = await interactive_startup()
        display_running_status(config, "THE WOLF (CRYPTO)")
        print(f"\nConfig: {config.to_dict()}")
    
    asyncio.run(test())
