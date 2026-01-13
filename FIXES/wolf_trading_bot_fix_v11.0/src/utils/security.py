"""
Security utilities for Wolf Trading Bot v11.0.
Handles secure configuration loading from .env file ONLY.

CRITICAL v11.0: 
- Authentication is loaded EXCLUSIVELY from .env file
- No YAML config for credentials
- Matches original v4.4 behavior
"""

import os
from pathlib import Path
from typing import Dict, Any, Optional

# Load .env file
try:
    from dotenv import load_dotenv
    # Load .env file from current directory
    load_dotenv()
except ImportError:
    # Manual .env loading if python-dotenv not installed
    def load_dotenv():
        env_path = Path('.env')
        if env_path.exists():
            with open(env_path, 'r') as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith('#') and '=' in line:
                        key, value = line.split('=', 1)
                        os.environ[key.strip()] = value.strip()
    load_dotenv()


class SecureConfigLoader:
    """
    Secure configuration loader for Wolf Trading Bot.
    
    CRITICAL v11.0: ALL credentials loaded from .env file ONLY.
    This matches the original v4.4 behavior.
    
    .env file must contain:
    - TELEGRAM_API_ID
    - TELEGRAM_API_HASH
    - BINGX_API_KEY
    - BINGX_API_SECRET
    - TESSERACT_CMD (optional)
    """
    
    def __init__(self):
        """Initialize the config loader."""
        # Ensure .env is loaded
        load_dotenv()
    
    def load_config(self) -> Dict[str, Any]:
        """
        Load configuration from .env file.
        
        CRITICAL: All credentials come from .env, not YAML.
        
        Returns:
            Configuration dictionary with credentials from .env
        """
        return {
            'telegram': {
                'api_id': os.getenv('TELEGRAM_API_ID', ''),
                'api_hash': os.getenv('TELEGRAM_API_HASH', ''),
                'session_name': os.getenv('TELEGRAM_SESSION_NAME', 'wolf_trading_bot'),
                'public_channel': {
                    'username': os.getenv('TELEGRAM_CHANNEL_USERNAME', 'thewolfofcrypto1'),
                    'title': os.getenv('TELEGRAM_CHANNEL_TITLE', 'THE WOLF (CRYPTO)'),
                },
                'vip_channel': {
                    'title': os.getenv('TELEGRAM_VIP_CHANNEL_TITLE', 'WOLF OFFICIAL VIP'),
                },
            },
            'bingx': {
                'api_key': os.getenv('BINGX_API_KEY', ''),
                'api_secret': os.getenv('BINGX_API_SECRET', ''),
                'base_url': os.getenv('BINGX_BASE_URL', 'https://open-api.bingx.com'),
            },
            'ocr': {
                'tesseract_cmd': os.getenv('TESSERACT_CMD', None),
            },
        }
    
    @staticmethod
    def require_env(key: str, default: Optional[str] = None) -> str:
        """
        Get a required environment variable from .env.
        
        Args:
            key: Environment variable name
            default: Default value if not found
            
        Returns:
            Environment variable value
            
        Raises:
            ValueError: If variable not found and no default
        """
        value = os.getenv(key, default)
        if value is None or value == '':
            raise ValueError(
                f"Required environment variable {key} not set in .env file.\n"
                f"Please add {key}=your_value to your .env file."
            )
        return value
    
    @staticmethod
    def get_env(key: str, default: str = "") -> str:
        """
        Get an optional environment variable from .env.
        
        Args:
            key: Environment variable name
            default: Default value if not found
            
        Returns:
            Environment variable value or default
        """
        return os.getenv(key, default)
    
    @staticmethod
    def validate_credentials() -> tuple:
        """
        Validate that all required credentials are set in .env.
        
        Returns:
            Tuple of (is_valid, error_message)
        """
        errors = []
        
        # Check Telegram credentials
        if not os.getenv('TELEGRAM_API_ID'):
            errors.append("TELEGRAM_API_ID not set")
        if not os.getenv('TELEGRAM_API_HASH'):
            errors.append("TELEGRAM_API_HASH not set")
        
        # Check BingX credentials
        if not os.getenv('BINGX_API_KEY'):
            errors.append("BINGX_API_KEY not set")
        if not os.getenv('BINGX_API_SECRET'):
            errors.append("BINGX_API_SECRET not set")
        
        if errors:
            return False, "Missing .env credentials:\n  - " + "\n  - ".join(errors)
        
        return True, "OK"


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


def create_env_template():
    """Create .env.example template file."""
    template = """# Wolf Trading Bot v11.0 - Environment Configuration
# =================================================
# Copy this file to .env and fill in your values
# ALL credentials are loaded from this file ONLY

# ─────────────────────────────────────────────────
# TELEGRAM CREDENTIALS (Required)
# Get these from https://my.telegram.org
# ─────────────────────────────────────────────────
TELEGRAM_API_ID=your_telegram_api_id
TELEGRAM_API_HASH=your_telegram_api_hash

# Optional: Custom session name
# TELEGRAM_SESSION_NAME=wolf_trading_bot

# Optional: Custom channel settings
# TELEGRAM_CHANNEL_USERNAME=thewolfofcrypto1
# TELEGRAM_CHANNEL_TITLE=THE WOLF (CRYPTO)
# TELEGRAM_VIP_CHANNEL_TITLE=WOLF OFFICIAL VIP

# ─────────────────────────────────────────────────
# BINGX API CREDENTIALS (Required)
# Create at BingX with TRADING ONLY permissions
# ─────────────────────────────────────────────────
BINGX_API_KEY=your_bingx_api_key
BINGX_API_SECRET=your_bingx_api_secret

# Optional: Custom base URL
# BINGX_BASE_URL=https://open-api.bingx.com

# ─────────────────────────────────────────────────
# OPTIONAL SETTINGS
# ─────────────────────────────────────────────────
# Tesseract OCR path (for VIP signal direction detection)
# Windows: TESSERACT_CMD=C:\\Program Files\\Tesseract-OCR\\tesseract.exe
# Linux: TESSERACT_CMD=/usr/bin/tesseract
# TESSERACT_CMD=
"""
    
    example_path = Path(".env.example")
    with open(example_path, 'w') as f:
        f.write(template)
    
    return example_path


# Export for easy access
__all__ = [
    'SecureConfigLoader',
    'mask_api_key',
    'create_env_template',
]
