"""
Main entry point for Wolf Trading Bot v11.0.
Telegram -> BingX Auto-Trading System

v11.0 Features (CRITICAL FIXES):
- CRITICAL FIX: Authentication from .env ONLY (no YAML fallback)
- CRITICAL FIX: Entry price precision preserved (0.02340 != 0.02)
- CRITICAL FIX: Futures sizing: quantity = (margin × leverage) / price
- CRITICAL FIX: GUI now properly integrated into startup flow
- CRITICAL FIX: WebSocket logging spam suppressed
- CRITICAL FIX: All 17 parameters exposed in settings menu
- NEW: Lightweight pixel-style GUI (no external dependencies)
- NEW: Auto-trade execution option (TRIGGER_LIMIT, no confirmation)
- NEW: Pixel-style GUI with exposure display
- NEW: WebSocket logging cleanup with animated spinner
- TRIGGER_LIMIT orders ONLY for entry
- TP/SL placed ONLY AFTER entry is FILLED (non-blocking)
- Hybrid WebSocket + REST fill detection (WS primary, REST fallback)
- Both feed the same state machine; first terminal event wins
- No duplicate TP/SL placements
- NUMBER-ONLY menu interface
- Settings persistence via settings.json
- NO LIMIT, NO MARKET orders for entry
"""

import asyncio
import signal
import sys
from pathlib import Path
from datetime import datetime

# Import pixel GUI components (pure terminal, no external dependencies)
from .pixel_gui import (
    PixelGUI, BotMode, BotStatus, WebSocketStatusIndicator, create_pixel_gui,
    Colors, clear_screen, show_message_box
)
from .startup import (
    interactive_startup, display_running_status, 
    display_signal_received, display_trade_executed, display_error
)
from .models import TelegramConfig, RuntimeConfig, TradeSignal, BotSettings
from .telegram_client import TelegramMonitor, create_telegram_session
from .bingx_client import SecureBingXClient
from .trade_executor import TradeExecutor, DryRunExecutor
from .utils.logging_setup import setup_logging, get_logger
from .utils.security import SecureConfigLoader
from .auto_trader import AutoTrader, AutoTraderConfig

# Import WebSocket client (optional - graceful fallback if unavailable)
try:
    from .ws_client import init_ws_client, WEBSOCKETS_AVAILABLE
except ImportError:
    WEBSOCKETS_AVAILABLE = False
    init_ws_client = None

logger = get_logger(__name__)

# Settings file path
SETTINGS_FILE = "settings.json"


def print_status(message: str, status: str = "info"):
    """Print status message with color."""
    icons = {
        "success": f"{Colors.GREEN}✓{Colors.RESET}",
        "error": f"{Colors.RED}✗{Colors.RESET}",
        "warning": f"{Colors.YELLOW}⚠{Colors.RESET}",
        "info": f"{Colors.CYAN}ℹ{Colors.RESET}",
    }
    icon = icons.get(status, icons["info"])
    print(f"{icon} {message}")


class WolfTradingBot:
    """
    Main bot controller that orchestrates all components.
    
    v11.0 Features:
    - CRITICAL FIX: .env-only authentication (no YAML)
    - CRITICAL FIX: Entry price precision preserved
    - CRITICAL FIX: Futures sizing: quantity = (margin × leverage) / price
    - CRITICAL FIX: All 17 parameters exposed
    - CRITICAL FIX: GUI properly integrated (pure terminal)
    - NEW: Auto-trade execution (TRIGGER_LIMIT, no confirmation when enabled)
    - NEW: Pixel-style GUI with exposure display (lightweight, no dependencies)
    - NEW: WebSocket animated spinner (replaces repetitive logs)
    - TRIGGER_LIMIT execution model
    - Hybrid WebSocket + REST fill detection
    - Settings persistence via settings.json
    - NUMBER-ONLY menu interface
    """
    
    def __init__(self):
        self.config_loader = SecureConfigLoader()
        self.runtime_config: RuntimeConfig = None
        self.telegram_monitor: TelegramMonitor = None
        self.trade_executor: TradeExecutor = None
        self.bingx_client: SecureBingXClient = None
        self._running = False
        self._settings: BotSettings = None
        self._ws_client = None
        
        # v11.0: Pixel GUI and auto-trader
        self._gui: PixelGUI = None
        self._auto_trader: AutoTrader = None
        self._ws_indicator: WebSocketStatusIndicator = None
    
    async def setup(self) -> bool:
        """
        Setup all components.
        
        v11.0: All credentials from .env file ONLY.
        
        Returns:
            True if setup successful
        """
        try:
            # ════════════════════════════════════════════════════════════════
            # v11.0: Load configuration from .env ONLY
            # ════════════════════════════════════════════════════════════════
            config = self.config_loader.load_config()
            
            # Validate credentials are set
            is_valid, error_msg = SecureConfigLoader.validate_credentials()
            if not is_valid:
                display_error(error_msg)
                print(f"\n{Colors.YELLOW}Please create/edit your .env file with the required credentials.{Colors.RESET}")
                print(f"{Colors.DIM}Copy .env.example to .env and fill in your values.{Colors.RESET}")
                return False
            
            # Create Telegram config from .env values
            telegram_config = TelegramConfig(
                api_id=int(config['telegram']['api_id']),
                api_hash=config['telegram']['api_hash'],
                session_name=config['telegram'].get('session_name', 'wolf_trading_bot'),
                public_channel_username=config['telegram']['public_channel'].get('username', 'thewolfofcrypto1'),
                public_channel_title=config['telegram']['public_channel'].get('title', 'THE WOLF (CRYPTO)'),
                vip_channel_title=config['telegram']['vip_channel'].get('title', 'WOLF OFFICIAL VIP'),
            )
            
            # Interactive startup configuration (NUMBER-ONLY interface with GUI)
            self.runtime_config = await interactive_startup()
            
            # Load settings for trigger/limit offsets and auto-trade
            self._settings = BotSettings.load(SETTINGS_FILE)
            
            # ════════════════════════════════════════════════════════════════
            # v11.0: Initialize Pixel GUI (pure terminal, no dependencies)
            # ════════════════════════════════════════════════════════════════
            self._gui = create_pixel_gui(
                margin_usdt=self.runtime_config.position_size_usdt,
                leverage=self.runtime_config.leverage,
                mode=BotMode.AUTO if self._settings.auto_trade_enabled else BotMode.MANUAL,
            )
            self._gui.set_status(BotStatus.CONNECTING)
            
            # ════════════════════════════════════════════════════════════════
            # v11.0: Initialize Auto-Trader
            # ════════════════════════════════════════════════════════════════
            auto_config = AutoTraderConfig(
                auto_trade_enabled=self._settings.auto_trade_enabled,
                execution_delay_ms=self._settings.auto_trade_execution_delay_ms,
                log_all_signals=True,
            )
            
            # Get tesseract path for Windows
            tesseract_cmd = config.get('ocr', {}).get('tesseract_cmd')
            
            # Create Telegram monitor
            self.telegram_monitor = TelegramMonitor(
                config=telegram_config,
                runtime_config=self.runtime_config,
                tesseract_cmd=tesseract_cmd,
            )
            
            # Create trade executor
            if self.runtime_config.dry_run:
                # Use dry run executor (no BingX client needed)
                self.trade_executor = DryRunExecutor(self.runtime_config)
                print_status("Dry run mode - trades will NOT be placed", "warning")
            else:
                # Create BingX client for live trading
                # v11.0: Credentials from .env ONLY
                bingx_api_key = SecureConfigLoader.require_env('BINGX_API_KEY')
                bingx_api_secret = SecureConfigLoader.require_env('BINGX_API_SECRET')
                
                # Create client with trigger/limit offsets from settings
                self.bingx_client = SecureBingXClient(
                    api_key=bingx_api_key,
                    api_secret=bingx_api_secret,
                    trigger_offset=self._settings.trigger_offset,
                    limit_offset=self._settings.limit_offset,
                )
                
                # Test API connection first
                logger.info("Testing BingX API connection...")
                success, message = await self.bingx_client.test_connection()
                if success:
                    print_status("BingX API connection successful", "success")
                else:
                    display_error(f"API connection failed: {message}")
                    print(f"{Colors.YELLOW}Please check your API key and secret in .env{Colors.RESET}")
                    return False
                
                # Initialize contracts cache for symbol validation (MANDATORY per prompt Section 7)
                logger.info("Initializing BingX contracts cache...")
                if not await self.bingx_client.initialize_contracts_cache():
                    print_status("Failed to initialize BingX contracts cache", "error")
                    print(f"{Colors.YELLOW}Symbol validation may not work properly{Colors.RESET}")
                else:
                    print_status("BingX contracts cache initialized", "success")
                
                # Set margin type to CROSS (per prompt Section 13)
                logger.info("Default margin type: CROSS")
                
                # ════════════════════════════════════════════════════════════════
                # v4.4/v11.0: Initialize WebSocket client for hybrid fill detection
                # v11.0: Added animated spinner for WebSocket status
                # ════════════════════════════════════════════════════════════════
                self._ws_indicator = WebSocketStatusIndicator()
                
                if WEBSOCKETS_AVAILABLE and init_ws_client:
                    try:
                        self._ws_indicator.start("Connecting to BingX WebSocket...")
                        logger.info("Initializing WebSocket client for hybrid fill detection...")
                        self._ws_client = init_ws_client(bingx_api_key, bingx_api_secret)
                        await self._ws_client.start()
                        self._ws_indicator.stop("WebSocket connected!")
                        print_status("WebSocket client initialized (hybrid fill detection active)", "success")
                    except Exception as e:
                        self._ws_indicator.stop(f"WebSocket failed: {e}")
                        logger.warning(f"WebSocket initialization failed (will use REST fallback): {e}")
                        print_status("WebSocket unavailable, using REST-only fill detection", "warning")
                else:
                    print_status("WebSocket library not available, using REST-only fill detection", "info")
                
                self.trade_executor = TradeExecutor(
                    bingx_client=self.bingx_client,
                    config=self.runtime_config,
                )
            
            # ════════════════════════════════════════════════════════════════
            # v11.0: Setup auto-trader with execute callback
            # ════════════════════════════════════════════════════════════════
            self._auto_trader = AutoTrader(
                config=auto_config,
                execute_callback=self.trade_executor.execute_signal if self.trade_executor else None,
            )
            
            # Register signal handler - use auto-trader's on_signal for proper routing
            self.telegram_monitor.add_signal_handler(self._on_signal)
            
            # Update GUI status
            self._gui.set_status(BotStatus.CONNECTED)
            
            return True
            
        except FileNotFoundError as e:
            display_error(f"Configuration file not found: {e}")
            print(f"{Colors.YELLOW}Please create your .env file with API credentials.{Colors.RESET}")
            return False
            
        except ValueError as e:
            display_error(f"Configuration error: {e}")
            return False
            
        except Exception as e:
            display_error(f"Setup failed: {e}")
            logger.exception("Setup failed")
            return False
    
    async def _on_signal(self, signal: TradeSignal):
        """
        Handle incoming trading signal.
        
        v11.0: Routes through auto-trader for proper execution flow.
        """
        try:
            # Update GUI with signal info
            if self._gui:
                self._gui.stats['signals'] += 1
            
            # Display signal received
            entry_low = signal.entry_price_low or signal.entry_price or 0
            entry_high = signal.entry_price_high or signal.entry_price or entry_low
            display_signal_received(
                symbol=signal.symbol,
                direction=signal.direction.value,
                entry_low=entry_low,
                entry_high=entry_high,
                auto_mode=self._auto_trader.is_auto_mode if self._auto_trader else False,
            )
            
            # Route through auto-trader
            if self._auto_trader:
                result = await self._auto_trader.on_signal(signal)
                
                # Update GUI based on result
                if self._gui:
                    status = 'executed' if result else ('skipped' if not self._auto_trader.is_auto_mode else 'failed')
                    self._gui.add_trade_activity(
                        symbol=signal.symbol,
                        direction=signal.direction.value,
                        entry_price=entry_low,
                        status=status,
                    )
                    if result:
                        self._gui.stats['executed'] += 1
                    elif not self._auto_trader.is_auto_mode:
                        self._gui.stats['skipped'] += 1
                    else:
                        self._gui.stats['failed'] += 1
            else:
                # Fallback to direct execution
                await self.trade_executor.execute_signal(signal)
                
        except Exception as e:
            logger.exception(f"Signal execution failed: {e}")
            if self._gui:
                self._gui.stats['failed'] += 1
    
    async def run(self):
        """Run the bot."""
        self._running = True
        
        try:
            # Connect to Telegram
            if not await self.telegram_monitor.connect():
                display_error("Failed to connect to Telegram")
                return
            
            # Update GUI status
            if self._gui:
                self._gui.set_status(BotStatus.MONITORING)
            
            # Display running status with GUI
            channel_title = getattr(
                self.telegram_monitor.channel_entity,
                'title',
                'THE WOLF (CRYPTO)'
            )
            
            # Update GUI with channel info
            if self._gui:
                self._gui.channel_name = channel_title
                self._gui.connected_at = datetime.now()
            
            display_running_status(self.runtime_config, channel_title)
            
            # Start monitoring
            await self.telegram_monitor.start_monitoring()
            
        except KeyboardInterrupt:
            print(f"\n{Colors.YELLOW}Shutting down...{Colors.RESET}")
        except Exception as e:
            logger.exception(f"Bot error: {e}")
            display_error(f"Bot error: {e}")
        finally:
            await self.shutdown()
    
    async def shutdown(self):
        """Gracefully shutdown the bot."""
        self._running = False
        
        # Update GUI status
        if self._gui:
            self._gui.set_status(BotStatus.STOPPED)
        
        print(f"\n{Colors.CYAN}Shutting down Wolf Trading Bot...{Colors.RESET}")
        
        if self.telegram_monitor:
            await self.telegram_monitor.disconnect()
        
        # Stop WebSocket client (v4.4/v11.0)
        if self._ws_client:
            try:
                await self._ws_client.stop()
            except:
                pass
        
        if self.bingx_client:
            await self.bingx_client.close()
        
        # Print statistics
        if self.trade_executor:
            print(f"\n{Colors.DIM}Statistics: {self.trade_executor.get_stats_summary()}{Colors.RESET}")
        
        if self._auto_trader:
            print(f"{Colors.DIM}Auto-trader: {self._auto_trader.get_stats_summary()}{Colors.RESET}")
        
        print(f"{Colors.GREEN}Goodbye!{Colors.RESET}")


async def main():
    """Main entry point."""
    # Setup logging with WebSocket spam filter
    setup_logging(log_dir="logs", filter_ws_spam=True)
    
    # Check for auth command
    if len(sys.argv) > 1 and sys.argv[1] == "auth":
        # Run Telegram authentication
        config_loader = SecureConfigLoader()
        try:
            config = config_loader.load_config()
            await create_telegram_session(
                api_id=int(config['telegram']['api_id']),
                api_hash=config['telegram']['api_hash'],
            )
        except Exception as e:
            display_error(f"Authentication failed: {e}")
        return
    
    # Create and run bot
    bot = WolfTradingBot()
    
    if await bot.setup():
        await bot.run()


def run():
    """Entry point for script execution."""
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    run()
