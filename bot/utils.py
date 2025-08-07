"""Utility functions and decorators for the Telegram VPN bot."""

import json
import logging
from datetime import datetime
from functools import wraps
from typing import Callable, Optional

from telegram import Update
from telegram.ext import ContextTypes
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import config
from .database import get_db_session
from .models import User, UserRole, AuditLog

logger = logging.getLogger(__name__)


async def log_action(
    user_id: int,
    action: str,
    target_type: Optional[str] = None,
    target_id: Optional[str] = None,
    details: Optional[str] = None
) -> None:
    """Log an action to the audit log.
    
    Args:
        user_id: ID of the user performing the action
        action: Action being performed
        target_type: Type of target (user, server, key, etc.)
        target_id: ID of the target
        details: Additional details about the action
    """
    async with get_db_session() as session:
        audit_log = AuditLog(
            user_id=user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details
        )
        session.add(audit_log)
        await session.commit()
        logger.info(f"Logged action: {action} by user {user_id}")


async def get_or_create_user(user_id: int, username: Optional[str], first_name: Optional[str], last_name: Optional[str]) -> User:
    """Get an existing user or create a new one.
    
    Args:
        user_id: Telegram user ID
        username: Telegram username
        first_name: User's first name
        last_name: User's last name
        
    Returns:
        User object
    """
    async with get_db_session() as session:
        # Try to get existing user
        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        
        if user:
            # Update user info if it has changed
            updated = False
            if user.username != username:
                user.username = username
                updated = True
            if user.first_name != first_name:
                user.first_name = first_name
                updated = True
            if user.last_name != last_name:
                user.last_name = last_name
                updated = True
            
            if updated:
                user.updated_at = datetime.utcnow()
                await session.commit()
                logger.info(f"Updated user info for {user_id}")
        else:
            # Create new user
            role = UserRole.ADMIN if user_id == config.ADMIN_TG_ID else UserRole.PENDING
            user = User(
                id=user_id,
                username=username,
                first_name=first_name,
                last_name=last_name,
                role=role
            )
            session.add(user)
            await session.commit()
            logger.info(f"Created new user {user_id} with role {role}")
            
            # Log the action
            await log_action(user_id, "user_registered", "user", str(user_id))
        
        return user


def admin_only(func: Callable) -> Callable:
    """Decorator to restrict access to admin users only."""
    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
        user = update.effective_user
        if not user:
            return
        
        if user.id != config.ADMIN_TG_ID:
            await update.message.reply_text("❌ Access denied. Admin privileges required.")
            await log_action(user.id, "access_denied", "command", func.__name__)
            return
        
        return await func(update, context, *args, **kwargs)
    
    return wrapper


def approved_only(func: Callable) -> Callable:
    """Decorator to restrict access to approved users only."""
    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
        user = update.effective_user
        if not user:
            return
        
        # Admin is always approved
        if user.id == config.ADMIN_TG_ID:
            return await func(update, context, *args, **kwargs)
        
        # Check if user is approved
        async with get_db_session() as session:
            result = await session.execute(select(User).where(User.id == user.id))
            db_user = result.scalar_one_or_none()
            
            if not db_user or db_user.role not in [UserRole.SALES, UserRole.ADMIN]:
                if db_user and db_user.role == UserRole.BLOCKED:
                    await update.message.reply_text("❌ Your access has been blocked.")
                else:
                    await update.message.reply_text("⏳ Your account is pending approval. Please wait for admin approval.")
                await log_action(user.id, "access_denied", "command", func.__name__)
                return
        
        return await func(update, context, *args, **kwargs)
    
    return wrapper


def format_user_info(user: User) -> str:
    """Format user information for display.
    
    Args:
        user: User object
        
    Returns:
        Formatted user information string
    """
    username_part = f"@{user.username}" if user.username else "No username"
    name_parts = []
    if user.first_name:
        name_parts.append(user.first_name)
    if user.last_name:
        name_parts.append(user.last_name)
    name = " ".join(name_parts) if name_parts else "No name"
    
    return f"ID: {user.id}\nUsername: {username_part}\nName: {name}\nRole: {user.role.value}"


def format_bytes(bytes_value: int) -> str:
    """Format bytes into human-readable format.
    
    Args:
        bytes_value: Number of bytes
        
    Returns:
        Human-readable string (e.g., "1.5 GB")
    """
    if bytes_value < 1024:
        return f"{bytes_value} B"
    elif bytes_value < 1024 * 1024:
        return f"{bytes_value / 1024:.1f} KB"
    elif bytes_value < 1024 * 1024 * 1024:
        return f"{bytes_value / (1024 * 1024):.1f} MB"
    else:
        return f"{bytes_value / (1024 * 1024 * 1024):.1f} GB"


def escape_markdown(text: str) -> str:
    """Escape special characters for Telegram MarkdownV2.
    
    Args:
        text: Text to escape
        
    Returns:
        Escaped text
    """
    special_chars = ['_', '*', '[', ']', '(', ')', '~', '`', '>', '#', '+', '-', '=', '|', '{', '}', '.', '!']
    for char in special_chars:
        text = text.replace(char, f'\\{char}')
    return text 