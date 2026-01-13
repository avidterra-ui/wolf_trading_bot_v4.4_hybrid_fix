"""
Main entry point for Wolf Trading Bot v4.4.
Telegram -> BingX Auto-Trading System

CRITICAL v4.4 Features (HYBRID WEBSOCKET + REST FILL DETECTION):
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

from rich.console import Console
from rich.panel import Panel

from .startup import interactive_startup, display_running_status
from .models import TelegramConfig, RuntimeConfig, TradeSignal, BotSettings
from .telegram_client import TelegramMonitor, create_telegram_session
from .bingx_client import SecureBingXClient
from .trade_executor import TradeExecutor, DryRunExecutor
from .utils.logging_setup import setup_logging, get_logger
from .utils.security import SecureConfigLoader

# Import WebSocket client (optional - graceful fallback if unavailable)
try:
    from .ws_client import init_ws_client, WEBSOCKETS_AVAILABLE
except ImportError:
    WEBSOCKETS_AVAILABLE = False
    init_ws_client = None

console = Console()
logger = get_logger(__name__)

# Settings file path
SETTINGS_FILE = "settings.json"


class WolfTradingBot:
    """
    Main bot controller that orchestrates all components.
    
    v4.4 Features:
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
    
    async def setup(self) -> bool:
        """
        Setup all components.
        
        Returns:
            True if setup successful
        """
        try:
            # Load configuration
            config = self.config_loader.load_config()
            
            # Create Telegram config
            telegram_config = TelegramConfig(
                api_id=int(config['telegram']['api_id']),
                api_hash=config['telegram']['api_hash'],
                session_name=config['telegram'].get('session_name', 'wolf_trading_bot'),
                public_channel_username=config['telegram']['public_channel'].get('username', 'thewolfofcrypto1'),
                public_channel_title=config['telegram']['public_channel'].get('title', 'THE WOLF (CRYPTO)'),
                vip_channel_title=config['telegram']['vip_channel'].get('title', 'WOLF OFFICIAL VIP'),
            )
            
            # Interactive startup configuration (NUMBER-ONLY interface)
            self.runtime_config = await interactive_startup()
            
            # Load settings for trigger/limit offsets
            self._settings = BotSettings.load(SETTINGS_FILE)
            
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
            else:
                # Create BingX client for live trading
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
                    console.print("[green]OK[/green] BingX API connection successful")
                else:
                    console.print(f"[bold red]API connection failed: {message}[/bold red]")
                    console.print("[yellow]Please check your API key and secret[/yellow]")
                    return False
                
                # Initialize contracts cache for symbol validation (MANDATORY per prompt Section 7)
                logger.info("Initializing BingX contracts cache...")
                if not await self.bingx_client.initialize_contracts_cache():
                    console.print("[bold red]Failed to initialize BingX contracts cache[/bold red]")
                    console.print("[yellow]Symbol validation may not work properly[/yellow]")
                else:
                    console.print("[green]OK[/green] BingX contracts cache initialized")
                
                # Set margin type to CROSS (per prompt Section 13)
                logger.info("Default margin type: CROSS")
                
                # ════════════════════════════════════════════════════════════════
                # v4.4: Initialize WebSocket client for hybrid fill detection
                # ════════════════════════════════════════════════════════════════
                if WEBSOCKETS_AVAILABLE and init_ws_client:
                    try:
                        logger.info("Initializing WebSocket client for hybrid fill detection...")
                        self._ws_client = init_ws_client(bingx_api_key, bingx_api_secret)
                        await self._ws_client.start()
                        console.print("[green]OK[/green] WebSocket client initialized (hybrid fill detection active)")
                    except Exception as e:
                        logger.warning(f"WebSocket initialization failed (will use REST fallback): {e}")
                        console.print("[yellow]WARN[/yellow] WebSocket unavailable, using REST-only fill detection")
                else:
                    console.print("[yellow]INFO[/yellow] WebSocket library not available, using REST-only fill detection")
                
                self.trade_executor = TradeExecutor(
                    bingx_client=self.bingx_client,
                    config=self.runtime_config,
                )
            
            # Register signal handler
            self.telegram_monitor.add_signal_handler(self._on_signal)
            
            return True
            
        except FileNotFoundError as e:
            console.print(f"[bold red]Configuration file not found: {e}[/bold red]")
            console.print("[yellow]Please create config/config.yaml from config.example.yaml[/yellow]")
            return False
            
        except ValueError as e:
            console.print(f"[bold red]Configuration error: {e}[/bold red]")
            return False
            
        except Exception as e:
            console.print(f"[bold red]Setup failed: {e}[/bold red]")
            logger.exception("Setup failed")
            return False
    
    async def _on_signal(self, signal: TradeSignal):
        """Handle incoming trading signal."""
        try:
            await self.trade_executor.execute_signal(signal)
        except Exception as e:
            logger.exception(f"Signal execution failed: {e}")
    
    async def run(self):
        """Run the bot."""
        self._running = True
        
        try:
            # Connect to Telegram
            if not await self.telegram_monitor.connect():
                console.print("[bold red]Failed to connect to Telegram[/bold red]")
                return
            
            # Display running status
            channel_title = getattr(
                self.telegram_monitor.channel_entity,
                'title',
                'THE WOLF (CRYPTO)'
            )
            display_running_status(self.runtime_config, channel_title)
            
            # Start monitoring
            await self.telegram_monitor.start_monitoring()
            
        except KeyboardInterrupt:
            console.print("\n[yellow]Shutting down...[/yellow]")
        except Exception as e:
            logger.exception(f"Bot error: {e}")
            console.print(f"[bold red]Bot error: {e}[/bold red]")
        finally:
            await self.shutdown()
    
    async def shutdown(self):
        """Gracefully shutdown the bot."""
        self._running = False
        
        console.print("\n[cyan]Shutting down Wolf Trading Bot...[/cyan]")
        
        if self.telegram_monitor:
            await self.telegram_monitor.disconnect()
        
        # Stop WebSocket client (v4.4)
        if self._ws_client:
            try:
                await self._ws_client.stop()
            except:
                pass
        
        if self.bingx_client:
            await self.bingx_client.close()
        
        # Print statistics
        if self.trade_executor:
            console.print(f"\n[dim]Statistics: {self.trade_executor.get_stats_summary()}[/dim]")
        
        console.print("[green]Goodbye![/green]")


async def main():
    """Main entry point."""
    # Setup logging
    setup_logging(log_dir="logs")
    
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
            console.print(f"[bold red]Authentication failed: {e}[/bold red]")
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
