"""Sales handlers for the Telegram VPN bot."""

import logging
from datetime import datetime
from typing import List

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, ConversationHandler
from telegram.helpers import escape_markdown
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..config import config
from ..database import get_db_session
from ..models import User, UserRole, Server, AccessKey, TrafficQuota, ValidityPeriod
from ..utils import approved_only, log_action, get_or_create_user, format_bytes
from ..outline import create_vpn_key, OutlineAPIError
from .admin import notify_admin_new_user

logger = logging.getLogger(__name__)

# Conversation states
SELECTING_SERVER, SELECTING_VALIDITY, SELECTING_QUOTA = range(3)


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /start command."""
    user = update.effective_user
    if not user:
        return
    
    # Get or create user in database
    db_user = await get_or_create_user(
        user.id,
        user.username,
        user.first_name,
        user.last_name
    )
    
    # If this is a new user (pending), notify admin
    if db_user.role == UserRole.PENDING:
        await notify_admin_new_user(context, db_user)
        await update.message.reply_text(
            "👋 Welcome to the VPN Bot!\n\n"
            "Your account is pending approval. You'll be notified once an admin approves your access.\n\n"
            "Please wait for approval before using the bot's features."
        )
        return
    
    if db_user.role == UserRole.BLOCKED:
        await update.message.reply_text(
            "🚫 Your account has been blocked. You cannot use this bot."
        )
        return
    
    # User is approved or admin
    await update.message.reply_text(
        f"👋 Welcome back, {user.first_name or 'User'}!\n\n"
        "🔑 Use /new to create a new VPN connection\n"
        "📋 Use /mykeys to view your active connections\n"
        "❓ Use /help for more information"
    )


@approved_only
async def start_new_key(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Start the new key creation process."""
    # Get available servers
    async with get_db_session() as session:
        result = await session.execute(select(Server).where(Server.is_active == True).order_by(Server.id))
        servers = result.scalars().all()
        
        if not servers:
            await update.message.reply_text(
                "❌ No VPN servers are currently available. Please try again later."
            )
            return ConversationHandler.END
        
        # Create inline keyboard with server options
        keyboard = []
        for server in servers:
            keyboard.append([InlineKeyboardButton(
                f"🖥️ {server.name}",
                callback_data=f"server:{server.id}"
            )])
        
        keyboard.append([InlineKeyboardButton("❌ Cancel", callback_data="cancel")])
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        await update.message.reply_text(
            "🖥️ **Choose a VPN Server:**\n\nSelect from the available servers below:",
            parse_mode='Markdown',
            reply_markup=reply_markup
        )
        
        return SELECTING_SERVER


async def handle_server_selection(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle server selection."""
    query = update.callback_query
    await query.answer()
    
    if query.data == "cancel":
        await query.edit_message_text("❌ VPN creation cancelled.")
        return ConversationHandler.END
    
    server_id = int(query.data.split(':')[1])
    context.user_data['server_id'] = server_id
    
    # Get server name for display
    async with get_db_session() as session:
        result = await session.execute(select(Server).where(Server.id == server_id))
        server = result.scalar_one_or_none()
        
        if not server:
            await query.edit_message_text("❌ Selected server not found.")
            return ConversationHandler.END
        
        context.user_data['server_name'] = server.name
    
    # Create validity period selection keyboard
    keyboard = [
        [InlineKeyboardButton("📅 1 Week", callback_data=f"validity:{ValidityPeriod.WEEK.value}")],
        [InlineKeyboardButton("📅 1 Month", callback_data=f"validity:{ValidityPeriod.MONTH.value}")],
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(
        f"✅ Server selected: **{server.name}**\n\n"
        "⏰ **Choose validity period:**",
        parse_mode='Markdown',
        reply_markup=reply_markup
    )
    
    return SELECTING_VALIDITY


async def handle_validity_selection(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle validity period selection."""
    query = update.callback_query
    await query.answer()
    
    if query.data == "cancel":
        await query.edit_message_text("❌ VPN creation cancelled.")
        return ConversationHandler.END
    
    validity = query.data.split(':')[1]
    context.user_data['validity'] = validity
    
    validity_display = "1 Week" if validity == ValidityPeriod.WEEK.value else "1 Month"
    
    # Create traffic quota selection keyboard
    keyboard = [
        [InlineKeyboardButton("📊 30 GB", callback_data=f"quota:{TrafficQuota.GB_30.value}")],
        [InlineKeyboardButton("📊 50 GB", callback_data=f"quota:{TrafficQuota.GB_50.value}")],
        [InlineKeyboardButton("📊 100 GB", callback_data=f"quota:{TrafficQuota.GB_100.value}")],
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(
        f"✅ Server: **{context.user_data['server_name']}**\n"
        f"✅ Validity: **{validity_display}**\n\n"
        "📊 **Choose traffic quota:**",
        parse_mode='Markdown',
        reply_markup=reply_markup
    )
    
    return SELECTING_QUOTA


async def handle_quota_selection(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle quota selection and create the VPN key."""
    query = update.callback_query
    await query.answer()
    
    if query.data == "cancel":
        await query.edit_message_text("❌ VPN creation cancelled.")
        return ConversationHandler.END
    
    quota = query.data.split(':')[1]
    server_id = context.user_data['server_id']
    validity = context.user_data['validity']
    
    # Show processing message
    await query.edit_message_text("⏳ Creating your VPN connection... Please wait.")
    
    try:
        # Get server details
        async with get_db_session() as session:
            result = await session.execute(select(Server).where(Server.id == server_id))
            server = result.scalar_one_or_none()
            
            if not server or not server.is_active:
                await query.edit_message_text("❌ Selected server is not available.")
                return ConversationHandler.END
            
            # Create VPN key
            outline_key_id, access_url, expires_at = await create_vpn_key(
                server.api_url,
                server.cert_sha256,
                query.from_user.username,
                query.from_user.id,
                TrafficQuota(quota),
                ValidityPeriod(validity)
            )
            
            # Save to database
            access_key = AccessKey(
                outline_key_id=outline_key_id,
                owner_id=query.from_user.id,
                server_id=server_id,
                name=f"{query.from_user.username or query.from_user.id}_{server.name}_{expires_at.strftime('%Y%m%d')}",
                access_url=access_url,
                traffic_quota=TrafficQuota(quota),
                validity_period=ValidityPeriod(validity),
                expires_at=expires_at
            )
            
            session.add(access_key)
            await session.commit()
            
            # Log the action
            await log_action(
                query.from_user.id,
                "vpn_key_created",
                "access_key",
                str(access_key.id),
                f"Created VPN key for server {server.name}, quota {quota}, validity {validity}"
            )
            
            # Format expiry date
            expires_str = expires_at.strftime("%Y-%m-%d %H:%M UTC")
            validity_display = "1 Week" if validity == ValidityPeriod.WEEK.value else "1 Month"
            
            # Send success message with connection details
            escaped_access_url = escape_markdown(access_url, version=2)
            message = (
                f"🎉 **VPN Connection Created Successfully\\!**\n\n"
                f"🖥️ **Server:** {escape_markdown(server.name, version=2)}\n"
                f"⏰ **Validity:** {escape_markdown(validity_display, version=2)}\n"
                f"📊 **Traffic Quota:** {escape_markdown(quota, version=2)}\n"
                f"⏰ **Expires:** {escape_markdown(expires_str, version=2)}\n\n"
                f"🔗 **Connection URL:**\n"
                f"`{escaped_access_url}`\n\n"
                f"📱 **Setup Instructions:**\n"
                f"1\\. Install Outline app on your device\n"
                f"2\\. Copy the connection URL above\n"
                f"3\\. Paste it in the Outline app\n"
                f"4\\. Start using your VPN\\!\n\n"
                f"📋 Use /mykeys to view all your connections"
            )
            
            await query.edit_message_text(message, parse_mode='MarkdownV2')
            
    except OutlineAPIError as e:
        logger.error(f"Failed to create VPN key: {e}")
        await query.edit_message_text(
            f"❌ Failed to create VPN connection: {e}\n\n"
            "Please try again later or contact support."
        )
    except Exception as e:
        logger.error(f"Unexpected error creating VPN key: {e}")
        await query.edit_message_text(
            "❌ An unexpected error occurred. Please try again later."
        )
    
    # Clear conversation data
    context.user_data.clear()
    return ConversationHandler.END


@approved_only
async def my_keys(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show user's VPN keys."""
    user_id = update.effective_user.id
    
    async with get_db_session() as session:
        result = await session.execute(
            select(AccessKey)
            .options(selectinload(AccessKey.server))
            .where(AccessKey.owner_id == user_id)
            .order_by(AccessKey.created_at.desc())
        )
        keys = result.scalars().all()
        
        if not keys:
            await update.message.reply_text(
                "📭 You don't have any VPN connections yet.\n\n"
                "Use /new to create your first VPN connection!"
            )
            return
        
        message = "🔑 **Your VPN Connections:**\n\n"
        
        active_keys = []
        expired_keys = []
        disabled_keys = []
        
        for key in keys:
            if key.disabled_at:
                disabled_keys.append(key)
            elif key.is_expired:
                expired_keys.append(key)
            else:
                active_keys.append(key)
        
        # Show active keys first
        if active_keys:
            message += "🟢 **Active Connections:**\n"
            for key in active_keys:
                expires_str = key.expires_at.strftime("%Y-%m-%d %H:%M")
                escaped_server_name = escape_markdown(key.server.name, version=2)
                escaped_quota = escape_markdown(key.traffic_quota, version=2)
                escaped_expires = escape_markdown(expires_str, version=2)
                escaped_url_preview = escape_markdown(key.access_url[:50] + "...", version=2)
                message += (
                    f"• **{escaped_server_name}** \\({escaped_quota}\\)\n"
                    f"  📅 Expires: {escaped_expires} UTC\n"
                    f"  🔗 `{escaped_url_preview}`\n\n"
                )
        
        # Show expired keys
        if expired_keys:
            message += "🔴 **Expired Connections:**\n"
            for key in expired_keys:
                expires_str = key.expires_at.strftime("%Y-%m-%d %H:%M")
                escaped_server_name = escape_markdown(key.server.name, version=2)
                escaped_quota = escape_markdown(key.traffic_quota, version=2)
                escaped_expires = escape_markdown(expires_str, version=2)
                message += (
                    f"• **{escaped_server_name}** \\({escaped_quota}\\)\n"
                    f"  📅 Expired: {escaped_expires} UTC\n\n"
                )
        
        # Show disabled keys
        if disabled_keys:
            message += "⚫ **Disabled Connections:**\n"
            for key in disabled_keys:
                disabled_str = key.disabled_at.strftime("%Y-%m-%d %H:%M")
                reason = key.disabled_reason or "Unknown"
                escaped_server_name = escape_markdown(key.server.name, version=2)
                escaped_quota = escape_markdown(key.traffic_quota, version=2)
                escaped_disabled = escape_markdown(disabled_str, version=2)
                escaped_reason = escape_markdown(reason, version=2)
                message += (
                    f"• **{escaped_server_name}** \\({escaped_quota}\\)\n"
                    f"  🚫 Disabled: {escaped_disabled} UTC\n"
                    f"  📝 Reason: {escaped_reason}\n\n"
                )
        
        message += f"📊 **Summary:** {len(active_keys)} active, {len(expired_keys)} expired, {len(disabled_keys)} disabled"
        
        await update.message.reply_text(message, parse_mode='MarkdownV2')


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show help information."""
    user = update.effective_user
    if not user:
        return
    
    is_admin = user.id == config.ADMIN_TG_ID
    
    message = "❓ **VPN Bot Help**\n\n"
    
    if is_admin:
        message += (
            "👑 **Admin Commands:**\n"
            "/approve <user_id> - Approve a pending user\n"
            "/block <user_id> - Block a user\n"
            "/addserver - Add a new VPN server\n"
            "/removeserver <server_id> - Remove a server\n"
            "/servers - List all servers\n\n"
        )
    
    message += (
        "👤 **User Commands:**\n"
        "/start - Start the bot and register\n"
        "/new - Create a new VPN connection\n"
        "/mykeys - View your VPN connections\n"
        "/help - Show this help message\n\n"
        "🔧 **How to use:**\n"
        "1. Use /new to create a VPN connection\n"
        "2. Choose your preferred server, validity, and quota\n"
        "3. Copy the connection URL and add it to your Outline app\n"
        "4. Use /mykeys to manage your connections\n\n"
        "📱 **Outline App:**\n"
        "Download from: https://getoutline.org/get-started/\n"
        "Available for iOS, Android, Windows, macOS, and Linux"
    )
    
    await update.message.reply_text(message, parse_mode='Markdown')


async def cancel_new_key(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Cancel the new key creation process."""
    await update.message.reply_text("❌ VPN creation cancelled.")
    context.user_data.clear()
    return ConversationHandler.END


# Conversation handler for creating new keys
new_key_conv_handler = ConversationHandler(
    entry_points=[],  # Will be set in main.py
    states={
        SELECTING_SERVER: [],
        SELECTING_VALIDITY: [],
        SELECTING_QUOTA: [],
    },
    fallbacks=[],
) 