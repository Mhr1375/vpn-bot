"""Tests for the VPN scheduler."""

import pytest
from datetime import datetime, timedelta
from unittest.mock import Mock, AsyncMock, patch

from bot.scheduler import VPNScheduler
from bot.models import AccessKey, Server, User


class TestVPNScheduler:
    """Test cases for VPNScheduler."""
    
    def test_init(self):
        """Test scheduler initialization."""
        mock_app = Mock()
        scheduler = VPNScheduler(mock_app)
        
        assert scheduler.telegram_app == mock_app
        assert scheduler.scheduler is not None
    
    def test_start(self):
        """Test scheduler start."""
        mock_app = Mock()
        scheduler = VPNScheduler(mock_app)
        
        with patch.object(scheduler.scheduler, 'add_job') as mock_add_job, \
             patch.object(scheduler.scheduler, 'start') as mock_start:
            
            scheduler.start()
            
            mock_add_job.assert_called_once()
            mock_start.assert_called_once()
    
    def test_stop(self):
        """Test scheduler stop."""
        mock_app = Mock()
        scheduler = VPNScheduler(mock_app)
        
        with patch.object(scheduler.scheduler, 'shutdown') as mock_shutdown:
            scheduler.stop()
            mock_shutdown.assert_called_once()
    
    @patch('bot.scheduler.get_db_session')
    @patch('bot.scheduler.delete_vpn_key')
    @patch('bot.scheduler.log_action')
    @pytest.mark.asyncio
    async def test_disable_expired_keys_success(self, mock_log_action, mock_delete_vpn_key, mock_get_db_session):
        """Test successful expired keys cleanup."""
        # Mock database session and data
        mock_session = AsyncMock()
        mock_get_db_session.return_value.__aenter__.return_value = mock_session
        
        # Create mock expired keys
        expired_key = Mock(spec=AccessKey)
        expired_key.id = 1
        expired_key.owner_id = 123
        expired_key.outline_key_id = 10
        expired_key.server.api_url = "https://example.com"
        expired_key.server.cert_sha256 = "abcd1234"
        expired_key.disabled_at = None
        expired_key.expires_at = datetime.utcnow() - timedelta(hours=1)
        
        mock_result = Mock()
        mock_result.scalars.return_value.all.return_value = [expired_key]
        mock_session.execute.return_value = mock_result
        
        # Mock Outline API success
        mock_delete_vpn_key.return_value = None
        
        # Create scheduler and run the job
        mock_app = Mock()
        scheduler = VPNScheduler(mock_app)
        
        await scheduler.disable_expired_keys()
        
        # Verify key was disabled
        assert expired_key.disabled_at is not None
        assert expired_key.disabled_reason == "expired"
        
        # Verify API was called
        mock_delete_vpn_key.assert_called_once_with(
            "https://example.com",
            "abcd1234",
            10
        )
        
        # Verify audit log
        mock_log_action.assert_called()
        
        # Verify database commit
        mock_session.commit.assert_called_once()
    
    @patch('bot.scheduler.get_db_session')
    @patch('bot.scheduler.delete_vpn_key')
    @patch('bot.scheduler.log_action')
    @pytest.mark.asyncio
    async def test_disable_expired_keys_no_keys(self, mock_log_action, mock_delete_vpn_key, mock_get_db_session):
        """Test expired keys cleanup with no expired keys."""
        # Mock database session with no expired keys
        mock_session = AsyncMock()
        mock_get_db_session.return_value.__aenter__.return_value = mock_session
        
        mock_result = Mock()
        mock_result.scalars.return_value.all.return_value = []
        mock_session.execute.return_value = mock_result
        
        # Create scheduler and run the job
        mock_app = Mock()
        scheduler = VPNScheduler(mock_app)
        
        await scheduler.disable_expired_keys()
        
        # Verify no API calls were made
        mock_delete_vpn_key.assert_not_called()
        mock_log_action.assert_not_called()
    
    @patch('bot.scheduler.get_db_session')
    @patch('bot.scheduler.delete_vpn_key')
    @patch('bot.scheduler.log_action')
    @pytest.mark.asyncio
    async def test_disable_expired_keys_api_error(self, mock_log_action, mock_delete_vpn_key, mock_get_db_session):
        """Test expired keys cleanup with API error."""
        # Mock database session and data
        mock_session = AsyncMock()
        mock_get_db_session.return_value.__aenter__.return_value = mock_session
        
        # Create mock expired key
        expired_key = Mock(spec=AccessKey)
        expired_key.id = 1
        expired_key.owner_id = 123
        expired_key.outline_key_id = 10
        expired_key.server.api_url = "https://example.com"
        expired_key.server.cert_sha256 = "abcd1234"
        expired_key.disabled_at = None
        expired_key.expires_at = datetime.utcnow() - timedelta(hours=1)
        
        mock_result = Mock()
        mock_result.scalars.return_value.all.return_value = [expired_key]
        mock_session.execute.return_value = mock_result
        
        # Mock Outline API error
        from bot.outline import OutlineAPIError
        mock_delete_vpn_key.side_effect = OutlineAPIError("API Error")
        
        # Create scheduler and run the job
        mock_app = Mock()
        scheduler = VPNScheduler(mock_app)
        
        await scheduler.disable_expired_keys()
        
        # Verify key was still disabled with error reason
        assert expired_key.disabled_at is not None
        assert expired_key.disabled_reason == "expired_api_error"
        
        # Verify error was logged
        mock_log_action.assert_called()
        
        # Verify database commit
        mock_session.commit.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_notify_user_key_expired(self):
        """Test user notification about expired key."""
        # Create mock app and key
        mock_app = Mock()
        mock_bot = AsyncMock()
        mock_app.bot = mock_bot
        
        expired_key = Mock(spec=AccessKey)
        expired_key.owner_id = 123
        expired_key.server.name = "Test Server"
        expired_key.traffic_quota = "30GB"
        expired_key.expires_at = datetime(2024, 1, 15, 12, 0, 0)
        
        # Create scheduler and test notification
        scheduler = VPNScheduler(mock_app)
        await scheduler._notify_user_key_expired(expired_key)
        
        # Verify message was sent
        mock_bot.send_message.assert_called_once()
        args, kwargs = mock_bot.send_message.call_args
        
        assert args[0] == 123  # user_id
        assert "Test Server" in args[1]  # message content
        assert "30GB" in args[1]
        assert kwargs['parse_mode'] == 'MarkdownV2'
    
    @patch('bot.scheduler.get_db_session')
    @pytest.mark.asyncio
    async def test_get_statistics(self, mock_get_db_session):
        """Test statistics gathering."""
        # Mock database session
        mock_session = AsyncMock()
        mock_get_db_session.return_value.__aenter__.return_value = mock_session
        
        # Mock users
        mock_users = [
            Mock(role=Mock(value="pending")),
            Mock(role=Mock(value="sales")),
            Mock(role=Mock(value="admin")),
        ]
        
        # Mock servers
        mock_servers = [
            Mock(is_active=True),
            Mock(is_active=True),
            Mock(is_active=False),
        ]
        
        # Mock access keys
        now = datetime.utcnow()
        mock_keys = [
            Mock(disabled_at=None, expires_at=now + timedelta(days=1)),  # active
            Mock(disabled_at=None, expires_at=now - timedelta(days=1)),  # expired
            Mock(disabled_at=now, expires_at=now + timedelta(days=1)),   # disabled
        ]
        
        # Mock database responses
        mock_session.execute.side_effect = [
            Mock(scalars=Mock(return_value=Mock(all=Mock(return_value=mock_users)))),
            Mock(scalars=Mock(return_value=Mock(all=Mock(return_value=mock_servers)))),
            Mock(scalars=Mock(return_value=Mock(all=Mock(return_value=mock_keys)))),
            Mock(scalars=Mock(return_value=Mock(all=Mock(return_value=[Mock()])))),  # recent logs
        ]
        
        # Create scheduler and get stats
        mock_app = Mock()
        scheduler = VPNScheduler(mock_app)
        stats = await scheduler.get_statistics()
        
        # Verify statistics
        assert stats['users']['total'] == 3
        assert stats['users']['pending'] == 1
        assert stats['users']['sales'] == 1
        assert stats['users']['admin'] == 1
        
        assert stats['servers']['total'] == 3
        assert stats['servers']['active'] == 2
        assert stats['servers']['inactive'] == 1
        
        assert stats['keys']['total'] == 3
        assert stats['keys']['active'] == 1
        assert stats['keys']['expired'] == 1
        assert stats['keys']['disabled'] == 1
        
        assert stats['recent_activity'] == 1
        assert 'timestamp' in stats 