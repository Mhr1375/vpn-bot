"""Admin handlers for the Telegram VPN bot."""

import json
import logging
from typing import List
from datetime import datetime

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, ConversationHandler
from telegram.helpers import escape_markdown
from sqlalchemy import select, delete
from sqlalchemy.orm import selectinload

from ..config import config
from ..database import get_db_session
from ..models import User, UserRole, Server, AccessKey, AuditLog
from ..utils import admin_only, log_action, format_user_info, get_or_create_user
from ..outline import delete_vpn_key, OutlineAPIError

logger = logging.getLogger(__name__)

# Conversation states
WAITING_SERVER_NAME, WAITING_API_URL, WAITING_CERT_SHA256 = range(3)


@admin_only
async def approve_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Approve a pending user."""
    if not context.args:
        await update.message.reply_text("Usage: /approve <user_id>")
        return
    
    try:
        user_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ Invalid user ID. Please provide a numeric user ID.")
        return
    
    async with get_db_session() as session:
        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        
        if not user:
            await update.message.reply_text(f"❌ User {user_id} not found.")
            return
        
        if user.role == UserRole.SALES:
            await update.message.reply_text(f"ℹ️ User {user_id} is already approved.")
            return
        
        if user.role == UserRole.ADMIN:
            await update.message.reply_text(f"ℹ️ User {user_id} is an admin.")
            return
        
        # Approve the user
        user.role = UserRole.SALES
        await session.commit()
        
        await log_action(
            update.effective_user.id,
            "user_approved",
            "user",
            str(user_id),
            f"Approved user {user_id}"
        )
        
        await update.message.reply_text(f"✅ User {user_id} has been approved.")
        
        # Notify the user
        try:
            await context.bot.send_message(
                user_id,
                "🎉 Your account has been approved! You can now use the VPN bot.\n\n"
                "Use /new to create a VPN connection or /help for more commands."
            )
        except Exception as e:
            logger.warning(f"Could not notify user {user_id}: {e}")


@admin_only
async def block_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Block a user."""
    if not context.args:
        await update.message.reply_text("Usage: /block <user_id>")
        return
    
    try:
        user_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ Invalid user ID. Please provide a numeric user ID.")
        return
    
    if user_id == config.ADMIN_TG_ID:
        await update.message.reply_text("❌ Cannot block the admin user.")
        return
    
    async with get_db_session() as session:
        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        
        if not user:
            await update.message.reply_text(f"❌ User {user_id} not found.")
            return
        
        if user.role == UserRole.BLOCKED:
            await update.message.reply_text(f"ℹ️ User {user_id} is already blocked.")
            return
        
        # Block the user
        user.role = UserRole.BLOCKED
        await session.commit()
        
        await log_action(
            update.effective_user.id,
            "user_blocked",
            "user",
            str(user_id),
            f"Blocked user {user_id}"
        )
        
        await update.message.reply_text(f"🚫 User {user_id} has been blocked.")
        
        # Notify the user
        try:
            await context.bot.send_message(
                user_id,
                "🚫 Your account has been blocked. You no longer have access to the VPN bot."
            )
        except Exception as e:
            logger.warning(f"Could not notify user {user_id}: {e}")


@admin_only
async def list_servers(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """List all VPN servers."""
    async with get_db_session() as session:
        result = await session.execute(select(Server).order_by(Server.id))
        servers = result.scalars().all()
        
        if not servers:
            await update.message.reply_text("📭 No servers configured.")
            return
        
        message = "🖥️ **VPN Servers:**\n\n"
        for server in servers:
            status = "🟢 Active" if server.is_active else "🔴 Inactive"
            escaped_name = escape_markdown(server.name, version=2)
            escaped_api_url = escape_markdown(server.api_url, version=2)
            escaped_cert = escape_markdown(server.cert_sha256[:16] + "...", version=2)
            escaped_created = escape_markdown(server.created_at.strftime('%Y-%m-%d %H:%M'), version=2)
            message += f"**ID:** {server.id}\n"
            message += f"**Name:** {escaped_name}\n"
            message += f"**Status:** {status}\n"
            message += f"**API URL:** `{escaped_api_url}`\n"
            message += f"**Cert SHA256:** `{escaped_cert}`\n"
            message += f"**Created:** {escaped_created}\n\n"
        
        await update.message.reply_text(message, parse_mode='MarkdownV2')


@admin_only
async def start_add_server(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Start the add server conversation."""
    await update.message.reply_text(
        "🖥️ Let's add a new VPN server.\n\n"
        "Please enter a name for the server:"
    )
    return WAITING_SERVER_NAME


async def get_server_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Get server name from user."""
    if not update.message or not update.message.text:
        await update.message.reply_text("❌ Please send a text message with the server name.")
        return WAITING_SERVER_NAME
    
    server_name = update.message.text.strip()
    
    if not server_name:
        await update.message.reply_text("❌ Server name cannot be empty. Please enter a valid name:")
        return WAITING_SERVER_NAME
    
    if len(server_name) > 100:
        await update.message.reply_text("❌ Server name too long. Please enter a name with less than 100 characters:")
        return WAITING_SERVER_NAME
    
    context.user_data['server_name'] = server_name
    logger.info(f"User {update.effective_user.id} set server name: {server_name}")
    
    await update.message.reply_text(
        f"✅ Server name set to: {server_name}\n\n"
        "Now please enter the API URL (e.g., https://your-server.com:12345/access-keys):"
    )
    return WAITING_API_URL


async def get_api_url(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Get API URL from user."""
    if not update.message or not update.message.text:
        await update.message.reply_text("❌ Please send a text message with the API URL.")
        return WAITING_API_URL
    
    api_url = update.message.text.strip()
    
    if not api_url.startswith(('http://', 'https://')):
        await update.message.reply_text(
            "❌ Invalid URL format. Please enter a valid URL starting with http:// or https://:"
        )
        return WAITING_API_URL
    
    if len(api_url) > 500:
        await update.message.reply_text("❌ URL too long. Please enter a shorter URL:")
        return WAITING_API_URL
    
    context.user_data['api_url'] = api_url
    logger.info(f"User {update.effective_user.id} set API URL: {api_url}")
    
    await update.message.reply_text(
        f"✅ API URL set to: {api_url}\n\n"
        "Finally, please enter the certificate SHA256 fingerprint:"
    )
    return WAITING_CERT_SHA256


async def get_cert_sha256(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Get certificate SHA256 and save the server."""
    if not update.message or not update.message.text:
        await update.message.reply_text("❌ Please send a text message with the certificate SHA256.")
        return WAITING_CERT_SHA256
    
    cert_sha256 = update.message.text.strip()
    
    if len(cert_sha256) != 64:
        await update.message.reply_text(
            "❌ Invalid SHA256 format. Please enter a valid 64-character SHA256 hash:"
        )
        return WAITING_CERT_SHA256
    
    # Validate that it's a valid hex string
    try:
        int(cert_sha256, 16)
    except ValueError:
        await update.message.reply_text(
            "❌ Invalid SHA256 format. Please enter a valid hexadecimal SHA256 hash:"
        )
        return WAITING_CERT_SHA256
    
    # Check that we have all required data
    if 'server_name' not in context.user_data or 'api_url' not in context.user_data:
        await update.message.reply_text(
            "❌ Missing server information. Please start over with /addserver"
        )
        context.user_data.clear()
        return ConversationHandler.END
    
    # Save the server
    try:
        async with get_db_session() as session:
            # Check if a server with the same API URL already exists
            existing_server = await session.execute(
                select(Server).where(Server.api_url == context.user_data['api_url'])
            )
            if existing_server.scalar_one_or_none():
                await update.message.reply_text(
                    "❌ A server with this API URL already exists. Please use a different URL."
                )
                return WAITING_API_URL
            
            server = Server(
                name=context.user_data['server_name'],
                api_url=context.user_data['api_url'],
                cert_sha256=cert_sha256
            )
            session.add(server)
            await session.commit()
            
            logger.info(f"User {update.effective_user.id} added server: {server.name} (ID: {server.id})")
            
            await log_action(
                update.effective_user.id,
                "server_added",
                "server",
                str(server.id),
                f"Added server {server.name}"
            )
            
            escaped_name = escape_markdown(server.name, version=2)
            escaped_api_url = escape_markdown(server.api_url, version=2)
            escaped_cert = escape_markdown(cert_sha256[:16] + "...", version=2)
            
            await update.message.reply_text(
                f"✅ Server added successfully\\!\n\n"
                f"**Name:** {escaped_name}\n"
                f"**ID:** {server.id}\n"
                f"**API URL:** {escaped_api_url}\n"
                f"**Cert SHA256:** {escaped_cert}",
                parse_mode='MarkdownV2'
            )
    except Exception as e:
        logger.error(f"Error adding server for user {update.effective_user.id}: {e}")
        await update.message.reply_text(
            "❌ An error occurred while adding the server. Please try again later."
        )
        context.user_data.clear()
        return ConversationHandler.END
    
    # Clear conversation data
    context.user_data.clear()
    return ConversationHandler.END


async def cancel_add_server(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Cancel the add server conversation."""
    await update.message.reply_text("❌ Server addition cancelled.")
    context.user_data.clear()
    return ConversationHandler.END


async def timeout_add_server(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle conversation timeout for add server."""
    if update.message:
        await update.message.reply_text(
            "⏰ Server addition timed out due to inactivity. Please run /addserver again to start over."
        )
    context.user_data.clear()
    return ConversationHandler.END


@admin_only
async def bot_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show bot status information for debugging."""
    try:
        async with get_db_session() as session:
            # Count users by role
            users_result = await session.execute(select(User))
            users = users_result.scalars().all()
            
            user_counts = {
                "pending": sum(1 for u in users if u.role == UserRole.PENDING),
                "sales": sum(1 for u in users if u.role == UserRole.SALES),
                "blocked": sum(1 for u in users if u.role == UserRole.BLOCKED),
                "admin": sum(1 for u in users if u.role == UserRole.ADMIN),
            }
            
            # Count servers
            servers_result = await session.execute(select(Server))
            servers = servers_result.scalars().all()
            active_servers = sum(1 for s in servers if s.is_active)
            
            # Count access keys
            keys_result = await session.execute(select(AccessKey))
            keys = keys_result.scalars().all()
            
            now = datetime.utcnow()
            active_keys = sum(1 for k in keys if k.disabled_at is None and k.expires_at > now)
            expired_keys = sum(1 for k in keys if k.disabled_at is None and k.expires_at <= now)
            disabled_keys = sum(1 for k in keys if k.disabled_at is not None)
            
            status_message = (
                f"🤖 **Bot Status**\n\n"
                f"👥 **Users:**\n"
                f"  • Total: {len(users)}\n"
                f"  • Pending: {user_counts['pending']}\n"
                f"  • Sales: {user_counts['sales']}\n"
                f"  • Blocked: {user_counts['blocked']}\n"
                f"  • Admin: {user_counts['admin']}\n\n"
                f"🖥️ **Servers:**\n"
                f"  • Total: {len(servers)}\n"
                f"  • Active: {active_servers}\n\n"
                f"🔑 **Access Keys:**\n"
                f"  • Total: {len(keys)}\n"
                f"  • Active: {active_keys}\n"
                f"  • Expired: {expired_keys}\n"
                f"  • Disabled: {disabled_keys}\n\n"
                f"⏰ **Timestamp:** {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC"
            )
            
            await update.message.reply_text(status_message)
            
    except Exception as e:
        logger.error(f"Error getting bot status: {e}")
        await update.message.reply_text(f"❌ Error retrieving bot status: {e}")


@admin_only
async def remove_server(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Remove a VPN server."""
    if not context.args:
        await update.message.reply_text("Usage: /removeserver <server_id>")
        return
    
    try:
        server_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ Invalid server ID. Please provide a numeric server ID.")
        return
    
    async with get_db_session() as session:
        # Get server with access keys
        result = await session.execute(
            select(Server).options(selectinload(Server.access_keys)).where(Server.id == server_id)
        )
        server = result.scalar_one_or_none()
        
        if not server:
            await update.message.reply_text(f"❌ Server {server_id} not found.")
            return
        
        # Disable all active access keys for this server
        active_keys = [key for key in server.access_keys if key.is_active]
        
        for key in active_keys:
            try:
                # Delete key from Outline server
                await delete_vpn_key(server.api_url, server.cert_sha256, key.outline_key_id)
                
                # Mark as disabled in database
                key.disabled_at = datetime.utcnow()
                key.disabled_reason = "server_removed"
                
            except OutlineAPIError as e:
                logger.error(f"Failed to delete key {key.id} from Outline: {e}")
                # Still mark as disabled in database
                key.disabled_at = datetime.utcnow()
                key.disabled_reason = "server_removed_api_error"
        
        # Remove the server
        await session.delete(server)
        await session.commit()
        
        await log_action(
            update.effective_user.id,
            "server_removed",
            "server",
            str(server_id),
            f"Removed server {server.name} with {len(active_keys)} active keys"
        )
        
        await update.message.reply_text(
            f"✅ Server '{server.name}' removed successfully.\n"
            f"🔑 {len(active_keys)} active access keys were disabled."
        )


async def handle_approval_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle approval/block callbacks from inline keyboards."""
    query = update.callback_query
    await query.answer()
    
    action, user_id = query.data.split(':')
    user_id = int(user_id)
    
    if query.from_user.id != config.ADMIN_TG_ID:
        await query.edit_message_text("❌ Only admin can perform this action.")
        return
    
    async with get_db_session() as session:
        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        
        if not user:
            await query.edit_message_text(f"❌ User {user_id} not found.")
            return
        
        if action == "approve":
            if user.role != UserRole.PENDING:
                await query.edit_message_text(f"ℹ️ User {user_id} is not pending approval.")
                return
            
            user.role = UserRole.SALES
            await session.commit()
            
            await log_action(
                query.from_user.id,
                "user_approved",
                "user",
                str(user_id),
                f"Approved user {user_id} via callback"
            )
            
            await query.edit_message_text(f"✅ User {user_id} approved successfully.")
            
            # Notify the user
            try:
                await context.bot.send_message(
                    user_id,
                    "🎉 Your account has been approved! You can now use the VPN bot.\n\n"
                    "Use /new to create a VPN connection or /help for more commands."
                )
            except Exception as e:
                logger.warning(f"Could not notify user {user_id}: {e}")
        
        elif action == "block":
            if user.role == UserRole.BLOCKED:
                await query.edit_message_text(f"ℹ️ User {user_id} is already blocked.")
                return
            
            user.role = UserRole.BLOCKED
            await session.commit()
            
            await log_action(
                query.from_user.id,
                "user_blocked",
                "user",
                str(user_id),
                f"Blocked user {user_id} via callback"
            )
            
            await query.edit_message_text(f"🚫 User {user_id} blocked successfully.")
            
            # Notify the user
            try:
                await context.bot.send_message(
                    user_id,
                    "🚫 Your account has been blocked. You no longer have access to the VPN bot."
                )
            except Exception as e:
                logger.warning(f"Could not notify user {user_id}: {e}")


async def notify_admin_new_user(context: ContextTypes.DEFAULT_TYPE, user: User) -> None:
    """Notify admin about a new user registration."""
    # Format user info with escaping for MarkdownV2
    username_part = f"@{user.username}" if user.username else "No username"
    name_parts = []
    if user.first_name:
        name_parts.append(user.first_name)
    if user.last_name:
        name_parts.append(user.last_name)
    name = " ".join(name_parts) if name_parts else "No name"
    
    escaped_username = escape_markdown(username_part, version=2)
    escaped_name = escape_markdown(name, version=2)
    escaped_role = escape_markdown(user.role.value, version=2)
    
    user_info = f"ID: {user.id}\nUsername: {escaped_username}\nName: {escaped_name}\nRole: {escaped_role}"
    
    message = (
        f"👤 **New User Registration**\n\n"
        f"{user_info}\n\n"
        f"Please choose an action:"
    )
    
    keyboard = [
        [
            InlineKeyboardButton("✅ Approve", callback_data=f"approve:{user.id}"),
            InlineKeyboardButton("🚫 Block", callback_data=f"block:{user.id}")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    try:
        await context.bot.send_message(
            config.ADMIN_TG_ID,
            message,
            parse_mode='MarkdownV2',
            reply_markup=reply_markup
        )
        logger.info(f"Notified admin about new user {user.id}")
    except Exception as e:
        logger.error(f"Failed to notify admin about new user {user.id}: {e}")


# Note: Conversation handler is properly configured in main.py 