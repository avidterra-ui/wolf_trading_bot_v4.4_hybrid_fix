"""
Interactive startup configuration for Wolf Trading Bot v4.3.
Implements NUMBER-ONLY interface per prompt Section 13.

CRITICAL v4.3 UI/UX REQUIREMENTS (Prompt Section 13):
- The bot must use a NUMBER-ONLY interface
- NO free-text input is allowed
- All user choices must be persisted in settings.json
- On startup: Load settings, display, prompt for action (1/2/3)
"""

import json
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.prompt import Prompt, IntPrompt
from rich import box

from .models import RuntimeConfig, TPSLMode, BotSettings


console = Console()

# Default settings file path
SETTINGS_FILE = "settings.json"


def display_banner():
    """Display the startup banner."""
    console.clear()
    banner = """
[bold cyan]
    +-------------------------------------------------------------------+
    |                                                                   |
    |     WOLF TRADING BOT v4.3                                         |
    |     TRIGGER_LIMIT EXECUTION MODEL                                 |
    |     Telegram -> BingX Auto-Trading System                         |
    |                                                                   |
    +-------------------------------------------------------------------+
[/bold cyan]
    """
    console.print(banner)


def display_security_info():
    """Display security information about bot permissions."""
    telegram_permissions = """
[bold yellow]TELEGRAM PERMISSIONS[/bold yellow]
[green]OK[/green] READ messages from: THE WOLF (CRYPTO)
[red]NO[/red] CANNOT read your private messages
[red]NO[/red] CANNOT read other channels/groups
[red]NO[/red] CANNOT send messages
[red]NO[/red] CANNOT access contacts
    """
    
    bingx_permissions = """
[bold yellow]BINGX API PERMISSIONS[/bold yellow]
[green]OK[/green] CAN place futures trades (TRIGGER_LIMIT ONLY)
[green]OK[/green] CAN set leverage and margin type
[green]OK[/green] CAN check available balance
[green]OK[/green] CAN read market prices
[red]NO[/red] CANNOT use LIMIT or MARKET orders for entry
[red]NO[/red] CANNOT withdraw funds
[red]NO[/red] CANNOT access wallet
[bold red]TRIGGER_LIMIT Orders ONLY - TP/SL placed AFTER fill[/bold red]
    """
    
    console.print(Panel(
        telegram_permissions + "\n" + bingx_permissions,
        title="[bold]Security & Permissions[/bold]",
        border_style="blue"
    ))


def load_settings() -> BotSettings:
    """
    Load settings from settings.json per prompt Section 13.
    
    Returns:
        BotSettings with loaded values or defaults.
    """
    filepath = Path(SETTINGS_FILE)
    if filepath.exists():
        try:
            with open(filepath, 'r') as f:
                data = json.load(f)
            console.print(f"[green]Loaded settings from {SETTINGS_FILE}[/green]")
            return BotSettings.from_dict(data)
        except (json.JSONDecodeError, TypeError) as e:
            console.print(f"[yellow]Warning: Could not load {SETTINGS_FILE}: {e}[/yellow]")
            console.print("[yellow]Using default settings.[/yellow]")
            return BotSettings()
    else:
        console.print(f"[yellow]No {SETTINGS_FILE} found. Using default settings.[/yellow]")
        return BotSettings()


def save_settings(settings: BotSettings):
    """
    Save settings to settings.json per prompt Section 13.
    """
    filepath = Path(SETTINGS_FILE)
    with open(filepath, 'w') as f:
        json.dump(settings.to_dict(), f, indent=2)
    console.print(f"[green]Settings saved to {SETTINGS_FILE}[/green]")


def display_current_settings(settings: BotSettings):
    """Display current settings in a formatted table."""
    table = Table(
        title="Current Settings",
        border_style="cyan",
        box=box.ROUNDED
    )
    table.add_column("Setting", style="cyan", width=35)
    table.add_column("Value", style="green", width=35)
    
    # Core settings per prompt Section 13
    table.add_row("Leverage", f"{settings.leverage}x")
    table.add_row("Margin Mode", settings.margin_mode)
    table.add_row("TP %", f"{settings.tp_percent}%")
    table.add_row("SL %", f"{settings.sl_percent}%")
    table.add_row("Trigger Offset", f"{settings.trigger_offset}")
    table.add_row("Limit Offset", f"{settings.limit_offset}")
    table.add_row("", "")  # Spacer
    
    # Additional settings
    table.add_row("Position Size (USDT)", f"${settings.position_size_usdt:.2f}")
    table.add_row("Max Trades Per Day", str(settings.max_trades_per_day))
    table.add_row("Price Tolerance", f"{settings.price_tolerance_percent * 100:.1f}%")
    table.add_row("", "")  # Spacer
    
    # Signal settings
    vip_status = "[green]ON[/green]" if settings.enable_vip_signals else "[red]OFF[/red]"
    free_status = "[green]ON[/green]" if settings.enable_free_signals else "[red]OFF[/red]"
    table.add_row("VIP Signals", vip_status)
    table.add_row("FREE Signals", free_status)
    table.add_row("FREE TP/SL Mode", settings.free_tp_sl_mode.upper())
    table.add_row("", "")  # Spacer
    
    # Operation mode
    if settings.dry_run:
        mode_display = "[bold green]DRY RUN (No real trades)[/bold green]"
    else:
        mode_display = "[bold red]LIVE TRADING (Real money!)[/bold red]"
    table.add_row("Operation Mode", mode_display)
    
    console.print(table)


def get_number_choice(prompt_text: str, min_val: int, max_val: int) -> int:
    """
    Get a numeric choice from user within range.
    
    Per prompt Section 13: Input must be numeric only.
    """
    while True:
        try:
            choice = IntPrompt.ask(prompt_text)
            if min_val <= choice <= max_val:
                return choice
            console.print(f"[red]Please enter a number between {min_val} and {max_val}[/red]")
        except ValueError:
            console.print(f"[red]Invalid input. Please enter a number.[/red]")


def modify_settings_menu(settings: BotSettings) -> BotSettings:
    """
    Modify settings flow per prompt Section 13.
    
    Each setting is selectable by number.
    """
    while True:
        console.print("\n[bold yellow]=== MODIFY SETTINGS ===[/bold yellow]\n")
        console.print("Select setting to modify:")
        console.print("1) Leverage")
        console.print("2) TP %")
        console.print("3) SL %")
        console.print("4) Trigger offset")
        console.print("5) Limit offset")
        console.print("6) Position size (USDT)")
        console.print("7) Max trades per day")
        console.print("8) Price tolerance %")
        console.print("9) VIP signals ON/OFF")
        console.print("10) FREE signals ON/OFF")
        console.print("11) FREE TP/SL mode")
        console.print("12) Operation mode (DRY RUN / LIVE)")
        console.print("13) Save and exit")
        
        choice = get_number_choice("\n[cyan]Enter choice (1-13)[/cyan]", 1, 13)
        
        if choice == 1:
            settings.leverage = get_number_choice("[cyan]Enter leverage (1-125)[/cyan]", 1, 125)
            console.print(f"[green]Leverage set to {settings.leverage}x[/green]")
            
        elif choice == 2:
            console.print("[dim]Enter TP percentage without leverage (e.g., 10 for 10%)[/dim]")
            val = get_number_choice("[cyan]Enter TP % (1-100)[/cyan]", 1, 100)
            settings.tp_percent = float(val)
            console.print(f"[green]TP set to {settings.tp_percent}%[/green]")
            
        elif choice == 3:
            console.print("[dim]Enter SL percentage without leverage (max 5% - hard cap)[/dim]")
            val = get_number_choice("[cyan]Enter SL % (1-5)[/cyan]", 1, 5)
            settings.sl_percent = float(val)
            console.print(f"[green]SL set to {settings.sl_percent}%[/green]")
            
        elif choice == 4:
            console.print("[dim]Trigger offset for stopPrice (e.g., 2 for 0.0002)[/dim]")
            val = get_number_choice("[cyan]Enter offset in basis points (1-10)[/cyan]", 1, 10)
            settings.trigger_offset = val / 10000.0
            console.print(f"[green]Trigger offset set to {settings.trigger_offset}[/green]")
            
        elif choice == 5:
            console.print("[dim]Limit offset for limitPrice (e.g., 5 for 0.0005)[/dim]")
            val = get_number_choice("[cyan]Enter offset in basis points (1-20)[/cyan]", 1, 20)
            settings.limit_offset = val / 10000.0
            console.print(f"[green]Limit offset set to {settings.limit_offset}[/green]")
            
        elif choice == 6:
            console.print("[dim]Position size in USDT per trade[/dim]")
            val = get_number_choice("[cyan]Enter position size (1-1000)[/cyan]", 1, 1000)
            settings.position_size_usdt = float(val)
            console.print(f"[green]Position size set to ${settings.position_size_usdt}[/green]")
            
        elif choice == 7:
            console.print("[dim]Maximum trades per day (0 for unlimited)[/dim]")
            val = get_number_choice("[cyan]Enter max trades (0-100)[/cyan]", 0, 100)
            settings.max_trades_per_day = val
            console.print(f"[green]Max trades per day set to {settings.max_trades_per_day}[/green]")
            
        elif choice == 8:
            console.print("[dim]Price tolerance as percentage (1-5%)[/dim]")
            val = get_number_choice("[cyan]Enter tolerance % (1-5)[/cyan]", 1, 5)
            settings.price_tolerance_percent = val / 100.0
            console.print(f"[green]Price tolerance set to {val}%[/green]")
            
        elif choice == 9:
            console.print("1) Enable VIP signals")
            console.print("2) Disable VIP signals")
            sub_choice = get_number_choice("[cyan]Enter choice (1-2)[/cyan]", 1, 2)
            settings.enable_vip_signals = (sub_choice == 1)
            status = "ON" if settings.enable_vip_signals else "OFF"
            console.print(f"[green]VIP signals {status}[/green]")
            
        elif choice == 10:
            console.print("1) Enable FREE signals")
            console.print("2) Disable FREE signals")
            sub_choice = get_number_choice("[cyan]Enter choice (1-2)[/cyan]", 1, 2)
            settings.enable_free_signals = (sub_choice == 1)
            status = "ON" if settings.enable_free_signals else "OFF"
            console.print(f"[green]FREE signals {status}[/green]")
            
        elif choice == 11:
            console.print("1) Use TP/SL from signal text")
            console.print("2) Use manual TP/SL percentages")
            sub_choice = get_number_choice("[cyan]Enter choice (1-2)[/cyan]", 1, 2)
            settings.free_tp_sl_mode = "from_signal" if sub_choice == 1 else "manual"
            console.print(f"[green]FREE TP/SL mode set to {settings.free_tp_sl_mode}[/green]")
            
        elif choice == 12:
            console.print("1) DRY RUN (No real trades)")
            console.print("2) LIVE TRADING (Real money!)")
            sub_choice = get_number_choice("[cyan]Enter choice (1-2)[/cyan]", 1, 2)
            if sub_choice == 2:
                console.print("\n[bold red]WARNING: You are about to enable LIVE TRADING![/bold red]")
                console.print("[red]Real money will be used. Losses are possible.[/red]")
                console.print("\n1) Yes, enable LIVE trading")
                console.print("2) No, keep DRY RUN")
                confirm = get_number_choice("[red]Confirm (1-2)[/red]", 1, 2)
                if confirm == 1:
                    settings.dry_run = False
                    console.print("[red]LIVE TRADING ENABLED[/red]")
                else:
                    console.print("[green]Keeping DRY RUN mode[/green]")
            else:
                settings.dry_run = True
                console.print("[green]DRY RUN mode enabled[/green]")
            
        elif choice == 13:
            # Save and exit
            save_settings(settings)
            console.print("[green]Settings saved![/green]")
            break
    
    return settings


def get_default_settings() -> BotSettings:
    """Get default settings per prompt Section 13."""
    return BotSettings(
        leverage=5,
        margin_mode="CROSS",
        tp_percent=10.0,
        sl_percent=2.0,
        trigger_offset=0.0002,
        limit_offset=0.0005,
        position_size_usdt=1.0,
        max_trades_per_day=5,
        price_tolerance_percent=0.03,
        dry_run=True,
        enable_vip_signals=True,
        enable_free_signals=True,
        free_tp_sl_mode="from_signal",
    )


async def interactive_startup() -> RuntimeConfig:
    """
    Interactive startup configuration per prompt Section 13.
    
    BOOT FLOW:
    1) Load settings.json if present
    2) Display settings clearly
    3) Prompt user:
        1) Continue with these settings
        2) Modify settings
        3) Reset to defaults
    
    Input must be numeric.
    
    Returns:
        RuntimeConfig with user-selected settings
    """
    display_banner()
    display_security_info()
    
    console.print("\n[dim]Press Enter to continue...[/dim]")
    input()
    
    # ═══════════════════════════════════════════════════════════════
    # STEP 1: Load settings.json if present (per prompt Section 13)
    # ═══════════════════════════════════════════════════════════════
    settings = load_settings()
    
    # ═══════════════════════════════════════════════════════════════
    # STEP 2: Display settings clearly
    # ═══════════════════════════════════════════════════════════════
    display_current_settings(settings)
    
    # ═══════════════════════════════════════════════════════════════
    # STEP 3: Prompt user (NUMBER-ONLY interface)
    # ═══════════════════════════════════════════════════════════════
    while True:
        console.print("\n[bold cyan]=== STARTUP OPTIONS ===[/bold cyan]")
        console.print("1) Continue with these settings")
        console.print("2) Modify settings")
        console.print("3) Reset to defaults")
        
        choice = get_number_choice("\n[cyan]Enter choice (1-3)[/cyan]", 1, 3)
        
        if choice == 1:
            # Continue with current settings
            console.print("[green]Continuing with current settings...[/green]")
            break
            
        elif choice == 2:
            # Modify settings
            settings = modify_settings_menu(settings)
            display_current_settings(settings)
            
        elif choice == 3:
            # Reset to defaults
            console.print("[yellow]Resetting to default settings...[/yellow]")
            settings = get_default_settings()
            save_settings(settings)
            display_current_settings(settings)
    
    # Validate at least one signal source is enabled
    if not settings.enable_vip_signals and not settings.enable_free_signals:
        console.print("[bold red]ERROR: At least one signal source must be enabled![/bold red]")
        console.print("[yellow]Enabling VIP signals...[/yellow]")
        settings.enable_vip_signals = True
        save_settings(settings)
    
    # Save final settings
    save_settings(settings)
    
    console.print("\n[bold green]Configuration complete. Starting bot...[/bold green]\n")
    
    # Convert to RuntimeConfig
    return settings.to_runtime_config()


def display_running_status(config: RuntimeConfig, channel_name: str):
    """Display running status banner."""
    vip_status = "ON" if config.enable_vip_signals else "OFF"
    free_status = "ON" if config.enable_free_signals else "OFF"
    mode = "DRY RUN" if config.dry_run else "LIVE"
    max_daily = "unlimited" if config.max_trades_per_day == 0 else str(config.max_trades_per_day)
    
    status_panel = Panel(
        f"[bold cyan]WOLF TRADING BOT v4.3 - RUNNING[/bold cyan]\n\n"
        f"Mode: [{'green' if config.dry_run else 'red'}]{mode}[/{'green' if config.dry_run else 'red'}] | "
        f"VIP: {vip_status} | FREE: {free_status}\n"
        f"Position: ${config.position_size_usdt:.2f} | Leverage: {config.leverage}x | "
        f"[bold]Max Daily: {max_daily}[/bold]\n"
        f"[bold red]TRIGGER_LIMIT ORDERS ONLY[/bold red]\n\n"
        f"[dim]Listening to: {channel_name}[/dim]",
        border_style="cyan",
        box=box.DOUBLE
    )
    console.print(status_panel)


def display_config_summary(config: RuntimeConfig):
    """Display configuration in colored table (for backward compatibility)."""
    table = Table(
        title="Configuration Summary",
        border_style="cyan",
        box=box.ROUNDED
    )
    table.add_column("Setting", style="cyan", width=35)
    table.add_column("Value", style="green", width=35)
    
    # Signal Sources
    vip_status = "[green]ON[/green]" if config.enable_vip_signals else "[red]OFF[/red]"
    free_status = "[green]ON[/green]" if config.enable_free_signals else "[red]OFF[/red]"
    table.add_row("VIP Signals", vip_status)
    table.add_row("FREE Signals", free_status)
    table.add_row("", "")  # Spacer
    
    # Position
    table.add_row("Position Size", f"${config.position_size_usdt:.2f} USDT")
    table.add_row("Leverage", f"{config.leverage}x")
    effective_exposure = config.position_size_usdt * config.leverage
    table.add_row("Effective Exposure", f"${effective_exposure:.2f} USDT")
    table.add_row("", "")  # Spacer
    
    # Daily Limits
    max_daily = "Unlimited" if config.max_trades_per_day == 0 else str(config.max_trades_per_day)
    table.add_row("[bold]Max Trades Per Day[/bold]", f"[bold]{max_daily}[/bold]")
    table.add_row("", "")  # Spacer
    
    # TP/SL
    table.add_row("Take Profit (no leverage)", f"{config.manual_tp_percent}%")
    table.add_row("Stop Loss (no leverage)", f"{config.manual_sl_percent}%")
    table.add_row("SL Hard Cap", f"[red]{config.sl_max_percent}% MAX[/red]")
    
    table.add_row("", "")  # Spacer
    
    # Tolerance
    table.add_row("Price Tolerance", f"{config.price_tolerance_percent*100:.1f}%")
    
    table.add_row("", "")  # Spacer
    
    # Order Type - Emphasize TRIGGER_LIMIT ONLY
    table.add_row("[bold]Order Type[/bold]", "[bold green]TRIGGER_LIMIT ONLY[/bold green]")
    
    # Mode
    if config.dry_run:
        mode_display = "[bold green]DRY RUN (No real trades)[/bold green]"
    else:
        mode_display = "[bold red]LIVE TRADING (Real money!)[/bold red]"
    table.add_row("Operation Mode", mode_display)
    
    console.print(table)
