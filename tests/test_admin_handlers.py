"""Tests for admin handlers with focus on content escaping."""

import pytest
from datetime import datetime
from unittest.mock import Mock, AsyncMock, patch

from telegram.helpers import escape_markdown
from bot.handlers.admin import list_servers, notify_admin_new_user
from bot.models import Server, User, UserRole


class TestAdminHandlersEscaping:
    """Test cases for proper content escaping in admin handlers."""
    
    @patch('bot.handlers.admin.get_db_session')
    @pytest.mark.asyncio
    async def test_list_servers_escapes_content(self, mock_get_db_session):
        """Test that list_servers properly escapes server information."""
        # Mock update
        mock_update = Mock()
        mock_update.message.reply_text = AsyncMock()
        
        # Mock database session
        mock_session = AsyncMock()
        mock_get_db_session.return_value.__aenter__.return_value = mock_session
        
        # Create mock servers with special characters
        mock_server1 = Mock(spec=Server)
        mock_server1.id = 1
        mock_server1.name = "Server & Test <special> #1"
        mock_server1.is_active = True
        mock_server1.api_url = "https://test.example.com:8080/api_endpoint"
        mock_server1.cert_sha256 = "abcd1234567890abcdef1234567890abcdef1234567890abcdef1234567890ab"
        mock_server1.created_at = datetime(2024, 1, 15, 12, 30, 45)
        
        mock_server2 = Mock(spec=Server)
        mock_server2.id = 2
        mock_server2.name = "Production (Main) Server #2"
        mock_server2.is_active = False
        mock_server2.api_url = "https://prod.example.com:9090/outline-api"
        mock_server2.cert_sha256 = "fedcba0987654321fedcba0987654321fedcba0987654321fedcba0987654321"
        mock_server2.created_at = datetime(2024, 1, 20, 14, 15, 30)
        
        # Mock database result
        mock_result = Mock()
        mock_result.scalars.return_value.all.return_value = [mock_server1, mock_server2]
        mock_session.execute.return_value = mock_result
        
        # Call the function
        await list_servers(mock_update, None)
        
        # Verify reply_text was called with properly escaped content
        mock_update.message.reply_text.assert_called_once()
        call_args = mock_update.message.reply_text.call_args
        message = call_args[0][0]
        parse_mode = call_args[1]['parse_mode']
        
        # Check that parse mode is MarkdownV2
        assert parse_mode == 'MarkdownV2'
        
        # Check that server names with special characters are escaped
        escaped_name1 = escape_markdown(mock_server1.name, version=2)
        escaped_name2 = escape_markdown(mock_server2.name, version=2)
        assert escaped_name1 in message
        assert escaped_name2 in message
        
        # Check that API URLs are properly escaped and wrapped in backticks
        escaped_url1 = escape_markdown(mock_server1.api_url, version=2)
        escaped_url2 = escape_markdown(mock_server2.api_url, version=2)
        assert f"`{escaped_url1}`" in message
        assert f"`{escaped_url2}`" in message
        
        # Check that certificate hashes are properly escaped
        escaped_cert1 = escape_markdown(mock_server1.cert_sha256[:16] + "...", version=2)
        escaped_cert2 = escape_markdown(mock_server2.cert_sha256[:16] + "...", version=2)
        assert f"`{escaped_cert1}`" in message
        assert f"`{escaped_cert2}`" in message
        
        # Check that dates are properly escaped
        escaped_date1 = escape_markdown("2024-01-15 12:30", version=2)
        escaped_date2 = escape_markdown("2024-01-20 14:15", version=2)
        assert escaped_date1 in message
        assert escaped_date2 in message
    
    @patch('bot.handlers.admin.get_db_session')
    @pytest.mark.asyncio
    async def test_list_servers_handles_empty_list(self, mock_get_db_session):
        """Test that list_servers handles empty server list correctly."""
        # Mock update
        mock_update = Mock()
        mock_update.message.reply_text = AsyncMock()
        
        # Mock database session with empty result
        mock_session = AsyncMock()
        mock_get_db_session.return_value.__aenter__.return_value = mock_session
        
        mock_result = Mock()
        mock_result.scalars.return_value.all.return_value = []
        mock_session.execute.return_value = mock_result
        
        # Call the function
        await list_servers(mock_update, None)
        
        # Verify reply_text was called with no servers message
        mock_update.message.reply_text.assert_called_once()
        call_args = mock_update.message.reply_text.call_args
        message = call_args[0][0]
        
        assert "📭 No servers configured." in message
    
    @patch('bot.handlers.admin.config')
    @pytest.mark.asyncio
    async def test_notify_admin_new_user_escapes_user_info(self, mock_config):
        """Test that notify_admin_new_user properly escapes user information."""
        # Mock config
        mock_config.ADMIN_TG_ID = 987654321
        
        # Mock context
        mock_context = Mock()
        mock_context.bot.send_message = AsyncMock()
        
        # Create mock user with special characters
        mock_user = Mock(spec=User)
        mock_user.id = 123456789
        mock_user.username = "test_user&special"
        mock_user.first_name = "John <Test>"
        mock_user.last_name = "Doe & Smith #1"
        mock_user.role = UserRole.PENDING
        
        # Call the function
        await notify_admin_new_user(mock_context, mock_user)
        
        # Verify send_message was called with properly escaped content
        mock_context.bot.send_message.assert_called_once()
        call_args = mock_context.bot.send_message.call_args
        admin_id = call_args[0][0]
        message = call_args[0][1]
        parse_mode = call_args[1]['parse_mode']
        reply_markup = call_args[1]['reply_markup']
        
        # Check that message was sent to admin
        assert admin_id == 987654321
        
        # Check that parse mode is MarkdownV2
        assert parse_mode == 'MarkdownV2'
        
        # Check that username with special characters is escaped
        escaped_username = escape_markdown(f"@{mock_user.username}", version=2)
        assert escaped_username in message
        
        # Check that name with special characters is escaped
        full_name = f"{mock_user.first_name} {mock_user.last_name}"
        escaped_name = escape_markdown(full_name, version=2)
        assert escaped_name in message
        
        # Check that role is escaped
        escaped_role = escape_markdown(mock_user.role.value, version=2)
        assert escaped_role in message
        
        # Check that user ID is included (numbers don't need escaping)
        assert str(mock_user.id) in message
        
        # Check that inline keyboard is present
        assert reply_markup is not None
        assert len(reply_markup.inline_keyboard) == 1
        assert len(reply_markup.inline_keyboard[0]) == 2
        
        # Check button callback data
        approve_button = reply_markup.inline_keyboard[0][0]
        block_button = reply_markup.inline_keyboard[0][1]
        assert approve_button.callback_data == f"approve:{mock_user.id}"
        assert block_button.callback_data == f"block:{mock_user.id}"
    
    @patch('bot.handlers.admin.config')
    @pytest.mark.asyncio
    async def test_notify_admin_new_user_handles_no_username(self, mock_config):
        """Test that notify_admin_new_user handles users with no username."""
        # Mock config
        mock_config.ADMIN_TG_ID = 987654321
        
        # Mock context
        mock_context = Mock()
        mock_context.bot.send_message = AsyncMock()
        
        # Create mock user without username
        mock_user = Mock(spec=User)
        mock_user.id = 123456789
        mock_user.username = None
        mock_user.first_name = "John"
        mock_user.last_name = None
        mock_user.role = UserRole.PENDING
        
        # Call the function
        await notify_admin_new_user(mock_context, mock_user)
        
        # Verify send_message was called
        mock_context.bot.send_message.assert_called_once()
        call_args = mock_context.bot.send_message.call_args
        message = call_args[0][1]
        
        # Check that "No username" is properly escaped and included
        escaped_no_username = escape_markdown("No username", version=2)
        assert escaped_no_username in message
        
        # Check that single name is included
        escaped_name = escape_markdown("John", version=2)
        assert escaped_name in message
    
    @patch('bot.handlers.admin.config')
    @pytest.mark.asyncio
    async def test_notify_admin_handles_send_message_error(self, mock_config):
        """Test that notify_admin_new_user handles send_message errors gracefully."""
        # Mock config
        mock_config.ADMIN_TG_ID = 987654321
        
        # Mock context with failing send_message
        mock_context = Mock()
        mock_context.bot.send_message = AsyncMock(side_effect=Exception("Network error"))
        
        # Create mock user
        mock_user = Mock(spec=User)
        mock_user.id = 123456789
        mock_user.username = "testuser"
        mock_user.first_name = "John"
        mock_user.last_name = "Doe"
        mock_user.role = UserRole.PENDING
        
        # Call the function - should not raise exception
        await notify_admin_new_user(mock_context, mock_user)
        
        # Verify send_message was attempted
        mock_context.bot.send_message.assert_called_once() 