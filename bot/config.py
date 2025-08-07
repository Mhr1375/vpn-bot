"""Configuration module for the Telegram VPN bot."""

import os
from typing import Optional
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()


class Config:
    """Application configuration class."""
    
    BOT_TOKEN: str = os.getenv("BOT_TOKEN", "")
    ADMIN_TG_ID: int = int(os.getenv("ADMIN_TG_ID", "0"))
    DB_URL: str = os.getenv("DB_URL", "sqlite+aiosqlite:///bot.db")
    TZ: str = os.getenv("TZ", "UTC")
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
    HEALTH_CHECK_PORT: int = int(os.getenv("HEALTH_CHECK_PORT", "8000"))
    
    @classmethod
    def validate(cls) -> None:
        """Validate required configuration values."""
        if not cls.BOT_TOKEN:
            raise ValueError("BOT_TOKEN environment variable is required")
        
        if cls.ADMIN_TG_ID <= 0:
            raise ValueError("ADMIN_TG_ID must be a valid Telegram user ID")


# Create global config instance
config = Config() 