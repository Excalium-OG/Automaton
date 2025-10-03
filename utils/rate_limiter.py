"""
Rate limiting and retry utilities for Discord API calls.
Implements exponential backoff for handling 429 (rate limit) errors.
"""
import asyncio
import logging
from typing import Callable, Any, TypeVar
import discord
from config import (
    RATE_LIMIT_INITIAL_DELAY,
    RATE_LIMIT_MAX_DELAY,
    RATE_LIMIT_BACKOFF_FACTOR,
    RATE_LIMIT_MAX_RETRIES
)

logger = logging.getLogger(__name__)

T = TypeVar('T')


async def with_retry(
    func: Callable[..., Any],
    *args,
    max_retries: int = RATE_LIMIT_MAX_RETRIES,
    **kwargs
) -> Any:
    """
    Execute a Discord API call with exponential backoff retry logic.
    
    Args:
        func: The async function to execute.
        *args: Positional arguments for the function.
        max_retries: Maximum number of retry attempts.
        **kwargs: Keyword arguments for the function.
        
    Returns:
        The result of the function call.
        
    Raises:
        The last exception if all retries are exhausted.
    """
    delay = RATE_LIMIT_INITIAL_DELAY
    last_exception = None
    
    for attempt in range(max_retries):
        try:
            return await func(*args, **kwargs)
        except discord.HTTPException as e:
            last_exception = e
            
            if e.status == 429:
                retry_after = e.retry_after if hasattr(e, 'retry_after') else delay
                logger.warning(
                    f"Rate limited (429). Retrying after {retry_after}s. "
                    f"Attempt {attempt + 1}/{max_retries}"
                )
                await asyncio.sleep(retry_after)
                delay = min(delay * RATE_LIMIT_BACKOFF_FACTOR, RATE_LIMIT_MAX_DELAY)
            else:
                logger.error(f"HTTP error {e.status}: {e.text}")
                raise
        except Exception as e:
            logger.error(f"Unexpected error in with_retry: {e}")
            raise
    
    logger.error(f"Max retries ({max_retries}) exceeded")
    raise last_exception


async def safe_send(channel: discord.TextChannel, content: str = None, **kwargs) -> discord.Message:
    """
    Safely send a message to a channel with retry logic.
    
    Args:
        channel: The channel to send the message to.
        content: The message content.
        **kwargs: Additional arguments for send().
        
    Returns:
        The sent message.
        
    Raises:
        discord.Forbidden: If the bot lacks permissions.
        discord.HTTPException: If sending fails after retries.
    """
    return await with_retry(channel.send, content, **kwargs)


async def safe_add_roles(member: discord.Member, *roles: discord.Role) -> None:
    """
    Safely add roles to a member with retry logic.
    
    Args:
        member: The member to add roles to.
        *roles: The roles to add.
        
    Raises:
        discord.Forbidden: If the bot lacks permissions.
        discord.HTTPException: If the operation fails after retries.
    """
    await with_retry(member.add_roles, *roles)


async def safe_remove_roles(member: discord.Member, *roles: discord.Role) -> None:
    """
    Safely remove roles from a member with retry logic.
    
    Args:
        member: The member to remove roles from.
        *roles: The roles to remove.
        
    Raises:
        discord.Forbidden: If the bot lacks permissions.
        discord.HTTPException: If the operation fails after retries.
    """
    await with_retry(member.remove_roles, *roles)


async def retry_with_backoff(func: Callable[..., Any], *args, **kwargs) -> Any:
    """
    Generic retry wrapper with exponential backoff for any async function.
    Alias for with_retry for backwards compatibility.
    
    Args:
        func: The async function to execute.
        *args: Positional arguments for the function.
        **kwargs: Keyword arguments for the function.
        
    Returns:
        The result of the function call.
    """
    return await with_retry(func, *args, **kwargs)


async def safe_api_call(func: Callable[..., Any], *args, max_retries: int = 3, **kwargs) -> Any:
    """
    Execute external API calls (YouTube, OpenAI, etc.) with retry logic.
    
    Args:
        func: The async function to execute.
        *args: Positional arguments for the function.
        max_retries: Maximum number of retry attempts (default: 3).
        **kwargs: Keyword arguments for the function.
        
    Returns:
        The result of the function call or None on failure.
    """
    delay = RATE_LIMIT_INITIAL_DELAY
    
    for attempt in range(max_retries):
        try:
            return await func(*args, **kwargs)
        except Exception as e:
            logger.warning(f"API call failed (attempt {attempt + 1}/{max_retries}): {e}")
            if attempt < max_retries - 1:
                await asyncio.sleep(delay)
                delay = min(delay * RATE_LIMIT_BACKOFF_FACTOR, RATE_LIMIT_MAX_DELAY)
            else:
                logger.error(f"API call failed after {max_retries} attempts")
                return None
