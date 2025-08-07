"""Scheduler for automatic VPN key expiry management."""

import logging
from datetime import datetime
from typing import List

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from telegram.ext import Application
from telegram.helpers import escape_markdown

from .database import get_db_session
from .models import AccessKey
from .outline import delete_vpn_key, OutlineAPIError
from .utils import log_action

logger = logging.getLogger(__name__)


class VPNScheduler:
    """Scheduler for VPN-related background tasks."""
    
    def __init__(self, telegram_app: Application):
        """Initialize the scheduler.
        
        Args:
            telegram_app: Telegram application instance for sending notifications
        """
        self.scheduler = AsyncIOScheduler()
        self.telegram_app = telegram_app
    
    def start(self) -> None:
        """Start the scheduler."""
        # Run expiry check every hour
        self.scheduler.add_job(
            self.disable_expired_keys,
            CronTrigger(minute=0),  # Run at the top of every hour
            id="disable_expired_keys",
            name="Disable expired VPN keys",
            replace_existing=True
        )
        
        self.scheduler.start()
        logger.info("VPN scheduler started")
    
    def stop(self) -> None:
        """Stop the scheduler."""
        self.scheduler.shutdown()
        logger.info("VPN scheduler stopped")
    
    async def disable_expired_keys(self) -> None:
        """Disable expired VPN keys and notify users."""
        logger.info("Starting expired keys cleanup")
        
        try:
            async with get_db_session() as session:
                # Find all active keys that have expired
                result = await session.execute(
                    select(AccessKey)
                    .options(selectinload(AccessKey.server), selectinload(AccessKey.owner))
                    .where(
                        AccessKey.disabled_at.is_(None),  # Not disabled
                        AccessKey.expires_at <= datetime.utcnow()  # Expired
                    )
                )
                expired_keys = result.scalars().all()
                
                if not expired_keys:
                    logger.info("No expired keys found")
                    return
                
                logger.info(f"Found {len(expired_keys)} expired keys to disable")
                
                disabled_count = 0
                error_count = 0
                
                for key in expired_keys:
                    try:
                        # Delete key from Outline server
                        await delete_vpn_key(
                            key.server.api_url,
                            key.server.cert_sha256,
                            key.outline_key_id
                        )
                        
                        # Mark as disabled in database
                        key.disabled_at = datetime.utcnow()
                        key.disabled_reason = "expired"
                        
                        disabled_count += 1
                        logger.info(f"Disabled expired key {key.id} for user {key.owner_id}")
                        
                        # Log the action
                        await log_action(
                            0,  # System action
                            "key_expired",
                            "access_key",
                            str(key.id),
                            f"Automatically disabled expired key for user {key.owner_id}"
                        )
                        
                        # Notify the user
                        await self._notify_user_key_expired(key)
                        
                    except OutlineAPIError as e:
                        logger.error(f"Failed to delete expired key {key.id} from Outline: {e}")
                        
                        # Still mark as disabled in database with error reason
                        key.disabled_at = datetime.utcnow()
                        key.disabled_reason = "expired_api_error"
                        error_count += 1
                        
                        # Log the error
                        await log_action(
                            0,  # System action
                            "key_expired_error",
                            "access_key",
                            str(key.id),
                            f"Failed to delete expired key from server: {e}"
                        )
                    
                    except Exception as e:
                        logger.error(f"Unexpected error disabling key {key.id}: {e}")
                        error_count += 1
                
                # Commit all changes
                await session.commit()
                
                logger.info(
                    f"Expired keys cleanup completed: "
                    f"{disabled_count} successfully disabled, {error_count} errors"
                )
                
        except Exception as e:
            logger.error(f"Error during expired keys cleanup: {e}")
    
    async def _notify_user_key_expired(self, key: AccessKey) -> None:
        """Notify user about expired VPN key.
        
        Args:
            key: Expired access key
        """
        try:
            expires_str = key.expires_at.strftime('%Y-%m-%d %H:%M UTC')
            escaped_server_name = escape_markdown(key.server.name, version=2)
            escaped_quota = escape_markdown(key.traffic_quota, version=2)
            escaped_expires = escape_markdown(expires_str, version=2)
            
            message = (
                f"⏰ **VPN Connection Expired**\n\n"
                f"Your VPN connection to **{escaped_server_name}** has expired and been disabled\\.\n\n"
                f"📊 **Traffic Quota:** {escaped_quota}\n"
                f"📅 **Expired on:** {escaped_expires}\n\n"
                f"🔑 Use /new to create a new VPN connection"
            )
            
            await self.telegram_app.bot.send_message(
                key.owner_id,
                message,
                parse_mode='MarkdownV2'
            )
            
            logger.info(f"Notified user {key.owner_id} about expired key {key.id}")
            
        except Exception as e:
            logger.warning(f"Failed to notify user {key.owner_id} about expired key: {e}")
    
    async def cleanup_old_audit_logs(self, days: int = 90) -> None:
        """Clean up old audit logs (optional maintenance task).
        
        Args:
            days: Number of days to keep logs
        """
        from .models import AuditLog
        from datetime import timedelta
        
        cutoff_date = datetime.utcnow() - timedelta(days=days)
        
        try:
            async with get_db_session() as session:
                result = await session.execute(
                    select(AuditLog).where(AuditLog.created_at < cutoff_date)
                )
                old_logs = result.scalars().all()
                
                if not old_logs:
                    logger.info("No old audit logs to clean up")
                    return
                
                # Delete old logs
                for log in old_logs:
                    await session.delete(log)
                
                await session.commit()
                logger.info(f"Cleaned up {len(old_logs)} old audit log entries")
                
        except Exception as e:
            logger.error(f"Error cleaning up old audit logs: {e}")
    
    async def get_statistics(self) -> dict:
        """Get system statistics for monitoring.
        
        Returns:
            Dictionary with system statistics
        """
        try:
            async with get_db_session() as session:
                from .models import User, Server, AccessKey, AuditLog
                
                # Count users by role
                users_result = await session.execute(select(User))
                users = users_result.scalars().all()
                
                user_stats = {
                    "total": len(users),
                    "pending": sum(1 for u in users if u.role.value == "pending"),
                    "sales": sum(1 for u in users if u.role.value == "sales"),
                    "blocked": sum(1 for u in users if u.role.value == "blocked"),
                    "admin": sum(1 for u in users if u.role.value == "admin"),
                }
                
                # Count servers
                servers_result = await session.execute(select(Server))
                servers = servers_result.scalars().all()
                
                server_stats = {
                    "total": len(servers),
                    "active": sum(1 for s in servers if s.is_active),
                    "inactive": sum(1 for s in servers if not s.is_active),
                }
                
                # Count access keys
                keys_result = await session.execute(select(AccessKey))
                keys = keys_result.scalars().all()
                
                now = datetime.utcnow()
                key_stats = {
                    "total": len(keys),
                    "active": sum(1 for k in keys if k.disabled_at is None and k.expires_at > now),
                    "expired": sum(1 for k in keys if k.disabled_at is None and k.expires_at <= now),
                    "disabled": sum(1 for k in keys if k.disabled_at is not None),
                }
                
                # Count recent audit logs (last 24 hours)
                from datetime import timedelta
                yesterday = datetime.utcnow() - timedelta(days=1)
                recent_logs_result = await session.execute(
                    select(AuditLog).where(AuditLog.created_at >= yesterday)
                )
                recent_logs_count = len(recent_logs_result.scalars().all())
                
                return {
                    "users": user_stats,
                    "servers": server_stats,
                    "keys": key_stats,
                    "recent_activity": recent_logs_count,
                    "timestamp": datetime.utcnow().isoformat(),
                }
                
        except Exception as e:
            logger.error(f"Error getting statistics: {e}")
            return {"error": str(e)}


# Global scheduler instance
vpn_scheduler: VPNScheduler = None


def init_scheduler(telegram_app: Application) -> VPNScheduler:
    """Initialize the global scheduler instance.
    
    Args:
        telegram_app: Telegram application instance
        
    Returns:
        Scheduler instance
    """
    global vpn_scheduler
    vpn_scheduler = VPNScheduler(telegram_app)
    return vpn_scheduler


def get_scheduler() -> VPNScheduler:
    """Get the global scheduler instance.
    
    Returns:
        Scheduler instance
        
    Raises:
        RuntimeError: If scheduler is not initialized
    """
    if vpn_scheduler is None:
        raise RuntimeError("Scheduler not initialized. Call init_scheduler() first.")
    return vpn_scheduler 