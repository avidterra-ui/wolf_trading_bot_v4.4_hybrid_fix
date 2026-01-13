"""
Logging setup for Wolf Trading Bot v10.0.
Configures logging with proper formatting and file rotation.

v10.0 FEATURES:
- Suppressed WebSocket spam logging
- Animated spinner integration for status updates
- Clean, readable log output
- File and console handlers with different levels
"""

import os
import sys
import logging
from pathlib import Path
from datetime import datetime
from typing import Optional
from logging.handlers import RotatingFileHandler

# Color codes for console output
COLORS = {
    'DEBUG': '\033[36m',      # Cyan
    'INFO': '\033[32m',       # Green
    'WARNING': '\033[33m',    # Yellow
    'ERROR': '\033[31m',      # Red
    'CRITICAL': '\033[35m',   # Magenta
    'RESET': '\033[0m',       # Reset
}


class ColoredFormatter(logging.Formatter):
    """Formatter that adds colors to console output."""
    
    def format(self, record):
        # Get color for this level
        color = COLORS.get(record.levelname, COLORS['RESET'])
        reset = COLORS['RESET']
        
        # Format time
        timestamp = datetime.fromtimestamp(record.created).strftime('%H:%M:%S')
        
        # Format message
        message = super().format(record)
        
        return f"{color}[{timestamp}] {record.levelname}: {message}{reset}"


class WebSocketFilter(logging.Filter):
    """
    Filter to suppress repetitive WebSocket log messages.
    
    v10.0 FIX: Prevents spam from WebSocket reconnection logs.
    """
    
    # Messages to filter out (or reduce frequency)
    FILTERED_PATTERNS = [
        "Connection closed: no close frame",
        "Reconnecting in",
        "Connecting to BingX WebSocket",
        "Connected to BingX WebSocket",
        "Subscribed to ACCOUNT_UPDATE",
        "Subscribed to ORDER_TRADE_UPDATE",
        "Sent ping",
        "Received pong",
    ]
    
    def __init__(self, max_per_minute: int = 2):
        super().__init__()
        self.max_per_minute = max_per_minute
        self._message_counts = {}
        self._last_reset = datetime.now()
    
    def filter(self, record):
        # Reset counts every minute
        now = datetime.now()
        if (now - self._last_reset).seconds >= 60:
            self._message_counts = {}
            self._last_reset = now
        
        # Check if message matches any filtered pattern
        message = record.getMessage()
        for pattern in self.FILTERED_PATTERNS:
            if pattern in message:
                # Count this message
                count = self._message_counts.get(pattern, 0)
                self._message_counts[pattern] = count + 1
                
                # Allow only max_per_minute messages
                if count >= self.max_per_minute:
                    return False
        
        return True


def setup_logging(
    log_dir: str = "logs",
    console_level: int = logging.INFO,
    file_level: int = logging.DEBUG,
    max_file_size: int = 10 * 1024 * 1024,  # 10 MB
    backup_count: int = 5,
    filter_ws_spam: bool = True,
) -> logging.Logger:
    """
    Setup logging for the bot.
    
    Args:
        log_dir: Directory for log files
        console_level: Logging level for console
        file_level: Logging level for file
        max_file_size: Max size per log file before rotation
        backup_count: Number of backup files to keep
        filter_ws_spam: Whether to filter WebSocket spam messages
        
    Returns:
        Root logger instance
    """
    # Create log directory
    log_path = Path(log_dir)
    log_path.mkdir(exist_ok=True)
    
    # Get root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)
    
    # Clear existing handlers
    root_logger.handlers = []
    
    # Console handler with colors
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(console_level)
    console_handler.setFormatter(ColoredFormatter('%(message)s'))
    
    # Add WebSocket filter to console
    if filter_ws_spam:
        console_handler.addFilter(WebSocketFilter(max_per_minute=2))
    
    root_logger.addHandler(console_handler)
    
    # File handler with rotation
    log_file = log_path / f"wolf_bot_{datetime.now().strftime('%Y%m%d')}.log"
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=max_file_size,
        backupCount=backup_count,
    )
    file_handler.setLevel(file_level)
    file_handler.setFormatter(logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    ))
    root_logger.addHandler(file_handler)
    
    # Suppress some noisy third-party loggers
    logging.getLogger('telethon').setLevel(logging.WARNING)
    logging.getLogger('websockets').setLevel(logging.WARNING)
    logging.getLogger('urllib3').setLevel(logging.WARNING)
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('httpcore').setLevel(logging.WARNING)
    logging.getLogger('asyncio').setLevel(logging.WARNING)
    
    return root_logger


def get_logger(name: str) -> logging.Logger:
    """
    Get a logger with the given name.
    
    Args:
        name: Logger name (usually __name__)
        
    Returns:
        Logger instance
    """
    return logging.getLogger(name)


class StatusUpdater:
    """
    Utility class for updating status on a single line.
    
    v10.0: Used for WebSocket status indicator.
    """
    
    def __init__(self):
        self._last_length = 0
    
    def update(self, message: str):
        """Update the status line in place."""
        # Clear previous line
        sys.stdout.write('\r' + ' ' * self._last_length + '\r')
        # Write new message
        sys.stdout.write(message)
        sys.stdout.flush()
        self._last_length = len(message)
    
    def clear(self):
        """Clear the status line."""
        sys.stdout.write('\r' + ' ' * self._last_length + '\r')
        sys.stdout.flush()
        self._last_length = 0
    
    def finish(self, final_message: Optional[str] = None):
        """Finish and optionally print final message."""
        self.clear()
        if final_message:
            print(final_message)


# Quick access functions
def info(message: str):
    """Log info message."""
    get_logger('wolf_bot').info(message)


def warning(message: str):
    """Log warning message."""
    get_logger('wolf_bot').warning(message)


def error(message: str):
    """Log error message."""
    get_logger('wolf_bot').error(message)


def debug(message: str):
    """Log debug message."""
    get_logger('wolf_bot').debug(message)
