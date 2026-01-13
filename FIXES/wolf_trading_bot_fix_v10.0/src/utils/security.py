"""
Security utilities for Wolf Trading Bot v10.0.
Handles secure configuration loading and API key management.
"""

import os
from pathlib import Path
from typing import Dict, Any, Optional

import yaml

# Optional dotenv support
try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv():
        """Fallback if python-dotenv not installed."""
        pass

from .logging_setup import get_logger

logger = get_logger(__name__)


class SecureConfigLoader:
    """
    Secure configuration loader for Wolf Trading Bot.
    
    Loads configuration from:
    1. config/config.yaml - Non-sensitive settings
    2. .env file - Sensitive API keys and secrets
    3. Environment variables (for deployment)
    """
    
    DEFAULT_CONFIG_PATH = "config/config.yaml"
    
    def __init__(self, config_path: Optional[str] = None):
        """
        Initialize the config loader.
        
        Args:
            config_path: Path to config file (default: config/config.yaml)
        """
        self.config_path = Path(config_path or self.DEFAULT_CONFIG_PATH)
        
        # Load environment variables from .env file
        load_dotenv()
    
    def load_config(self) -> Dict[str, Any]:
        """
        Load configuration from YAML file.
        
        Returns:
            Configuration dictionary
            
        Raises:
            FileNotFoundError: If config file doesn't exist
            ValueError: If config file is invalid
        """
        if not self.config_path.exists():
            # Return minimal default config
            return self._get_default_config()
        
        try:
            with open(self.config_path, 'r', encoding='utf-8') as f:
                config = yaml.safe_load(f) or {}
            
            # Merge with defaults
            return self._merge_with_defaults(config)
            
        except yaml.YAMLError as e:
            raise ValueError(f"Invalid YAML in config file: {e}")
    
    def _get_default_config(self) -> Dict[str, Any]:
        """Get default configuration."""
        return {
            'telegram': {
                'api_id': os.getenv('TELEGRAM_API_ID', ''),
                'api_hash': os.getenv('TELEGRAM_API_HASH', ''),
                'session_name': 'wolf_trading_bot',
                'public_channel': {
                    'username': 'thewolfofcrypto1',
                    'title': 'THE WOLF (CRYPTO)',
                },
                'vip_channel': {
                    'title': 'WOLF OFFICIAL VIP',
                },
            },
            'bingx': {
                'api_key': os.getenv('BINGX_API_KEY', ''),
                'api_secret': os.getenv('BINGX_API_SECRET', ''),
                'base_url': 'https://open-api.bingx.com',
            },
            'ocr': {
                'tesseract_cmd': os.getenv('TESSERACT_CMD', None),
            },
            'trading': {
                'default_leverage': 50,
                'margin_mode': 'CROSS',
                'dry_run': True,
            },
        }
    
    def _merge_with_defaults(self, config: Dict[str, Any]) -> Dict[str, Any]:
        """Merge user config with defaults."""
        defaults = self._get_default_config()
        
        def deep_merge(base: dict, override: dict) -> dict:
            result = base.copy()
            for key, value in override.items():
                if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                    result[key] = deep_merge(result[key], value)
                else:
                    result[key] = value
            return result
        
        return deep_merge(defaults, config)
    
    @staticmethod
    def require_env(key: str, default: Optional[str] = None) -> str:
        """
        Get a required environment variable.
        
        Args:
            key: Environment variable name
            default: Default value if not found
            
        Returns:
            Environment variable value
            
        Raises:
            ValueError: If variable not found and no default
        """
        value = os.getenv(key, default)
        if value is None:
            raise ValueError(f"Required environment variable {key} not set")
        return value
    
    @staticmethod
    def get_env(key: str, default: str = "") -> str:
        """
        Get an optional environment variable.
        
        Args:
            key: Environment variable name
            default: Default value if not found
            
        Returns:
            Environment variable value or default
        """
        return os.getenv(key, default)


def mask_api_key(api_key: str, visible_chars: int = 4) -> str:
    """
    Mask an API key for safe logging.
    
    Args:
        api_key: The API key to mask
        visible_chars: Number of characters to show at start and end
        
    Returns:
        Masked API key (e.g., "abcd****wxyz")
    """
    if not api_key:
        return "<not set>"
    
    if len(api_key) <= visible_chars * 2:
        return "*" * len(api_key)
    
    start = api_key[:visible_chars]
    end = api_key[-visible_chars:]
    masked_len = len(api_key) - visible_chars * 2
    
    return f"{start}{'*' * masked_len}{end}"


def validate_api_credentials(api_key: str, api_secret: str) -> tuple:
    """
    Validate API credentials format.
    
    Args:
        api_key: BingX API key
        api_secret: BingX API secret
        
    Returns:
        Tuple of (is_valid, error_message)
    """
    if not api_key:
        return False, "API key is empty"
    
    if not api_secret:
        return False, "API secret is empty"
    
    # Basic format validation
    if len(api_key) < 10:
        return False, "API key seems too short"
    
    if len(api_secret) < 10:
        return False, "API secret seems too short"
    
    return True, "OK"


def create_example_env_file():
    """Create an example .env file if it doesn't exist."""
    env_example = """# Wolf Trading Bot Environment Variables
# Copy this file to .env and fill in your values

# Telegram API credentials (from https://my.telegram.org)
TELEGRAM_API_ID=your_api_id
TELEGRAM_API_HASH=your_api_hash

# BingX API credentials (create at BingX with TRADING ONLY permissions)
BINGX_API_KEY=your_bingx_api_key
BINGX_API_SECRET=your_bingx_api_secret

# Optional: Tesseract OCR path (for VIP signal direction detection)
# TESSERACT_CMD=C:\\Program Files\\Tesseract-OCR\\tesseract.exe
"""
    
    example_path = Path(".env.example")
    if not example_path.exists():
        with open(example_path, 'w') as f:
            f.write(env_example)
        logger.info("Created .env.example file")
