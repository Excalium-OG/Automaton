"""
Central configuration module for the Discord bot.
Manages constants, defaults, and provides access to the database pool.
"""
import os
from typing import Optional
import asyncpg

# Database pool instance (initialized in main.py)
db_pool: Optional[asyncpg.Pool] = None

# Moderation defaults
DEFAULT_MUTE_DURATION_MINUTES = 15
DEFAULT_CENSOR_THRESHOLD = 3
DEFAULT_CENSOR_WINDOW_MINUTES = 3
DEFAULT_SPAM_THRESHOLD = 30
DEFAULT_SPAM_WINDOW_MINUTES = 1
DEFAULT_AUTO_MUTE_ENABLED = True
DEFAULT_AUTO_DELETE_CENSORED = False
DEFAULT_MUTE_MESSAGE = "You have been muted for {duration} minutes for violating server rules."

# Rate limiting configuration
RATE_LIMIT_INITIAL_DELAY = 1.0
RATE_LIMIT_MAX_DELAY = 60.0
RATE_LIMIT_BACKOFF_FACTOR = 2.0
RATE_LIMIT_MAX_RETRIES = 5

# Environment variables
DISCORD_BOT_TOKEN = os.getenv('DISCORD_BOT_TOKEN')
DATABASE_URL = os.getenv('DATABASE_URL')
RUN_KEEPALIVE = os.getenv('RUN_KEEPALIVE', 'false').lower() == 'true'

def get_db_pool() -> Optional[asyncpg.Pool]:
    """
    Get the global database connection pool.
    
    Returns:
        The asyncpg connection pool or None if not initialized.
    """
    return db_pool


def set_db_pool(pool: asyncpg.Pool) -> None:
    """
    Set the global database connection pool.
    
    Args:
        pool: The asyncpg connection pool to use.
    """
    global db_pool
    db_pool = pool
