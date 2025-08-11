"""Main entry point for the Telegram VPN bot."""

import asyncio
import logging
import signal
import sys
from typing import Optional

from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ConversationHandler,
    filters
)

from .config import config
from .database import init_database
from .handlers.admin import (
    approve_user,
    block_user,
    list_servers,
    bot_status,
    start_add_server,
    get_server_name,
    get_api_url,
    get_cert_sha256,
    cancel_add_server,
    timeout_add_server,
    remove_server,
    handle_approval_callback,
    WAITING_SERVER_NAME,
    WAITING_API_URL,
    WAITING_CERT_SHA256
)
from .handlers.sales import (
    start_command,
    start_new_key,
    handle_server_selection,
    handle_validity_selection,
    handle_quota_selection,
    my_keys,
    help_command,
    cancel_new_key,
    SELECTING_SERVER,
    SELECTING_VALIDITY,
    SELECTING_QUOTA
)
from .scheduler import init_scheduler

# Configure logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=getattr(logging, config.LOG_LEVEL),
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('bot.log', encoding='utf-8')
    ]
)

# Suppress some noisy loggers
logging.getLogger('httpx').setLevel(logging.WARNING)
logging.getLogger('telegram').setLevel(logging.WARNING)
logging.getLogger('apscheduler').setLevel(logging.WARNING)

logger = logging.getLogger(__name__)


class VPNBot:
    """Main VPN bot application."""
    
    def __init__(self):
        """Initialize the bot."""
        self.application: Optional[Application] = None
        self.scheduler = None
    
    async def setup(self) -> None:
        """Set up the bot application and database."""
        # Validate configuration
        config.validate()
        
        # Initialize database
        await init_database()
        logger.info("Database initialized")
        
        # Create Telegram application
        self.application = Application.builder().token(config.BOT_TOKEN).build()
        
        # Set up handlers
        self._setup_handlers()
        
        # Initialize scheduler
        self.scheduler = init_scheduler(self.application)
        
        logger.info("Bot setup completed")
    
    def _setup_handlers(self) -> None:
        """Set up command and message handlers."""
        if not self.application:
            raise RuntimeError("Application not initialized")
        
        # Admin conversation handler for adding servers
        add_server_conv_handler = ConversationHandler(
            entry_points=[CommandHandler("addserver", start_add_server)],
            states={
                WAITING_SERVER_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_server_name)],
                WAITING_API_URL: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_api_url)],
                WAITING_CERT_SHA256: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_cert_sha256)],
            },
            fallbacks=[
                CommandHandler("cancel", cancel_add_server),
                MessageHandler(filters.COMMAND, cancel_add_server)  # Cancel on any other command
            ],
            conversation_timeout=300,  # 5 minutes timeout
            name="add_server_conversation",
            persistent=False,
            allow_reentry=True,
            per_message=False
        )
        
        # User conversation handler for creating new keys
        new_key_conv_handler = ConversationHandler(
            entry_points=[CommandHandler("new", start_new_key)],
            states={
                SELECTING_SERVER: [CallbackQueryHandler(handle_server_selection)],
                SELECTING_VALIDITY: [CallbackQueryHandler(handle_validity_selection)],
                SELECTING_QUOTA: [CallbackQueryHandler(handle_quota_selection)],
            },
            fallbacks=[
                CommandHandler("cancel", cancel_new_key),
                MessageHandler(filters.COMMAND, cancel_new_key)  # Cancel on any other command
            ],
            conversation_timeout=300,  # 5 minutes timeout
            name="new_key_conversation",
            persistent=False,
            allow_reentry=True,
            per_message=False
        )
        
        # Add conversation handlers
        self.application.add_handler(add_server_conv_handler)
        self.application.add_handler(new_key_conv_handler)
        
        # Admin command handlers
        self.application.add_handler(CommandHandler("approve", approve_user))
        self.application.add_handler(CommandHandler("block", block_user))
        self.application.add_handler(CommandHandler("servers", list_servers))
        self.application.add_handler(CommandHandler("status", bot_status))
        self.application.add_handler(CommandHandler("removeserver", remove_server))
        
        # User command handlers
        self.application.add_handler(CommandHandler("start", start_command))
        self.application.add_handler(CommandHandler("mykeys", my_keys))
        self.application.add_handler(CommandHandler("help", help_command))
        
        # Callback query handlers
        self.application.add_handler(CallbackQueryHandler(handle_approval_callback, pattern=r"^(approve|block):"))
        
        # Error handler
        self.application.add_error_handler(self._error_handler)
        
        logger.info("Handlers set up")
    
    async def _error_handler(self, update, context) -> None:
        """Handle errors in the bot."""
        logger.error(f"Exception while handling an update: {context.error}")
        
        # Try to send error message to user if possible
        if update and update.effective_chat:
            try:
                await context.bot.send_message(
                    update.effective_chat.id,
                    "❌ An error occurred while processing your request. Please try again later."
                )
            except Exception:
                pass  # Ignore if we can't send the error message
    
    async def start(self) -> None:
        """Start the bot and scheduler."""
        if not self.application:
            raise RuntimeError("Bot not set up. Call setup() first.")
        
        logger.info("Starting VPN bot...")
        
        # Start health check server in background
        from .health import start_health_server_async
        asyncio.create_task(start_health_server_async())
        
        # Start scheduler
        self.scheduler.start()
        
        # Start the bot
        await self.application.initialize()
        await self.application.start()
        await self.application.updater.start_polling(
            drop_pending_updates=True,
            allowed_updates=['message', 'callback_query']
        )
        
        logger.info("VPN bot started successfully")
    
    async def stop(self) -> None:
        """Stop the bot and scheduler."""
        logger.info("Stopping VPN bot...")
        
        if self.scheduler:
            self.scheduler.stop()
        
        if self.application:
            await self.application.updater.stop()
            await self.application.stop()
            await self.application.shutdown()
        
        logger.info("VPN bot stopped")


# Global bot instance
bot_instance: Optional[VPNBot] = None


async def main() -> None:
    """Main function to run the bot."""
    global bot_instance
    
    try:
        # Create and set up bot
        bot_instance = VPNBot()
        await bot_instance.setup()
        
        # Set up signal handlers for graceful shutdown
        def signal_handler(signum, frame):
            logger.info(f"Received signal {signum}, shutting down...")
            asyncio.create_task(shutdown())
        
        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)
        
        # Start the bot
        await bot_instance.start()
        
        # Keep the bot running
        while True:
            await asyncio.sleep(1)
            
    except KeyboardInterrupt:
        logger.info("Received keyboard interrupt, shutting down...")
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        raise
    finally:
        await shutdown()


async def shutdown() -> None:
    """Graceful shutdown of the bot."""
    global bot_instance
    
    if bot_instance:
        await bot_instance.stop()
        bot_instance = None
    
    logger.info("Shutdown completed")


def run_bot() -> None:
    """Entry point for running the bot."""
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bot stopped by user")
    except Exception as e:
        logger.error(f"Bot crashed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    run_bot() 