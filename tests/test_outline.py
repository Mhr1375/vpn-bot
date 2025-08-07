"""Tests for the Outline API client."""

import pytest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch, AsyncMock

from bot.outline import (
    OutlineClient,
    OutlineAPIError,
    get_quota_bytes,
    get_validity_timedelta,
    generate_key_name,
    create_vpn_key,
    delete_vpn_key
)
from bot.models import TrafficQuota, ValidityPeriod


class TestOutlineClient:
    """Test cases for OutlineClient."""
    
    def test_init(self):
        """Test client initialization."""
        client = OutlineClient("https://example.com:12345", "abcd1234")
        assert client.api_url == "https://example.com:12345"
        assert client.cert_sha256 == "abcd1234"
        assert client.session is not None
    
    def test_init_strips_trailing_slash(self):
        """Test that trailing slashes are stripped from API URL."""
        client = OutlineClient("https://example.com:12345/", "abcd1234")
        assert client.api_url == "https://example.com:12345"
    
    @patch('bot.outline.requests.Session.post')
    def test_create_access_key_success(self, mock_post):
        """Test successful access key creation."""
        mock_response = Mock()
        mock_response.raise_for_status.return_value = None
        mock_response.json.return_value = {
            'id': 1,
            'accessUrl': 'ss://test-access-url'
        }
        mock_post.return_value = mock_response
        
        client = OutlineClient("https://example.com", "abcd1234")
        key_id, access_url = client.create_access_key()
        
        assert key_id == 1
        assert access_url == 'ss://test-access-url'
        mock_post.assert_called_once_with("https://example.com/access-keys")
    
    @patch('bot.outline.requests.Session.post')
    def test_create_access_key_request_error(self, mock_post):
        """Test access key creation with request error."""
        from requests.exceptions import RequestException
        mock_post.side_effect = RequestException("Network error")
        
        client = OutlineClient("https://example.com", "abcd1234")
        
        with pytest.raises(OutlineAPIError, match="Failed to create access key"):
            client.create_access_key()
    
    @patch('bot.outline.requests.Session.post')
    def test_create_access_key_invalid_response(self, mock_post):
        """Test access key creation with invalid response."""
        mock_response = Mock()
        mock_response.raise_for_status.return_value = None
        mock_response.json.return_value = {'invalid': 'response'}
        mock_post.return_value = mock_response
        
        client = OutlineClient("https://example.com", "abcd1234")
        
        with pytest.raises(OutlineAPIError, match="Invalid response from server"):
            client.create_access_key()
    
    @patch('bot.outline.requests.Session.put')
    def test_set_key_name_success(self, mock_put):
        """Test successful key name setting."""
        mock_response = Mock()
        mock_response.raise_for_status.return_value = None
        mock_put.return_value = mock_response
        
        client = OutlineClient("https://example.com", "abcd1234")
        client.set_key_name(1, "test-key")
        
        mock_put.assert_called_once_with(
            "https://example.com/access-keys/1/name",
            json={"name": "test-key"}
        )
    
    @patch('bot.outline.requests.Session.put')
    def test_set_data_limit_success(self, mock_put):
        """Test successful data limit setting."""
        mock_response = Mock()
        mock_response.raise_for_status.return_value = None
        mock_put.return_value = mock_response
        
        client = OutlineClient("https://example.com", "abcd1234")
        client.set_data_limit(1, 1073741824)  # 1 GB
        
        mock_put.assert_called_once_with(
            "https://example.com/access-keys/1/data-limit",
            json={"limit": {"bytes": 1073741824}}
        )
    
    @patch('bot.outline.requests.Session.delete')
    def test_delete_access_key_success(self, mock_delete):
        """Test successful access key deletion."""
        mock_response = Mock()
        mock_response.raise_for_status.return_value = None
        mock_delete.return_value = mock_response
        
        client = OutlineClient("https://example.com", "abcd1234")
        client.delete_access_key(1)
        
        mock_delete.assert_called_once_with("https://example.com/access-keys/1")


class TestUtilityFunctions:
    """Test cases for utility functions."""
    
    def test_get_quota_bytes(self):
        """Test quota conversion to bytes."""
        assert get_quota_bytes(TrafficQuota.GB_30) == 30 * 1024 * 1024 * 1024
        assert get_quota_bytes(TrafficQuota.GB_50) == 50 * 1024 * 1024 * 1024
        assert get_quota_bytes(TrafficQuota.GB_100) == 100 * 1024 * 1024 * 1024
    
    def test_get_validity_timedelta(self):
        """Test validity period conversion to timedelta."""
        assert get_validity_timedelta(ValidityPeriod.WEEK) == timedelta(weeks=1)
        assert get_validity_timedelta(ValidityPeriod.MONTH) == timedelta(days=30)
    
    def test_generate_key_name_with_username(self):
        """Test key name generation with username."""
        expires_at = datetime(2024, 1, 15, 12, 0, 0)
        name = generate_key_name("testuser", 123456, expires_at)
        assert name == "testuser_123456_2024-01-15"
    
    def test_generate_key_name_without_username(self):
        """Test key name generation without username."""
        expires_at = datetime(2024, 1, 15, 12, 0, 0)
        name = generate_key_name("", 123456, expires_at)
        assert name == "user_123456_2024-01-15"
    
    def test_generate_key_name_none_username(self):
        """Test key name generation with None username."""
        expires_at = datetime(2024, 1, 15, 12, 0, 0)
        name = generate_key_name(None, 123456, expires_at)
        assert name == "user_123456_2024-01-15"


class TestHighLevelFunctions:
    """Test cases for high-level functions."""
    
    @patch('bot.outline.OutlineClient')
    @pytest.mark.asyncio
    async def test_create_vpn_key_success(self, mock_client_class):
        """Test successful VPN key creation."""
        # Mock the client instance
        mock_client = Mock()
        mock_client.create_access_key.return_value = (1, "ss://test-url")
        mock_client.set_key_name.return_value = None
        mock_client.set_data_limit.return_value = None
        mock_client_class.return_value = mock_client
        
        # Test the function
        key_id, access_url, expires_at = await create_vpn_key(
            "https://example.com",
            "abcd1234",
            "testuser",
            123456,
            TrafficQuota.GB_30,
            ValidityPeriod.WEEK
        )
        
        # Verify results
        assert key_id == 1
        assert access_url == "ss://test-url"
        assert isinstance(expires_at, datetime)
        
        # Verify client calls
        mock_client.create_access_key.assert_called_once()
        mock_client.set_key_name.assert_called_once()
        mock_client.set_data_limit.assert_called_once_with(1, 30 * 1024 * 1024 * 1024)
    
    @patch('bot.outline.OutlineClient')
    @pytest.mark.asyncio
    async def test_delete_vpn_key_success(self, mock_client_class):
        """Test successful VPN key deletion."""
        # Mock the client instance
        mock_client = Mock()
        mock_client.delete_access_key.return_value = None
        mock_client_class.return_value = mock_client
        
        # Test the function
        await delete_vpn_key("https://example.com", "abcd1234", 1)
        
        # Verify client call
        mock_client.delete_access_key.assert_called_once_with(1)
    
    @patch('bot.outline.OutlineClient')
    @pytest.mark.asyncio
    async def test_create_vpn_key_api_error(self, mock_client_class):
        """Test VPN key creation with API error."""
        # Mock the client to raise an error
        mock_client = Mock()
        mock_client.create_access_key.side_effect = OutlineAPIError("API Error")
        mock_client_class.return_value = mock_client
        
        # Test that the error is propagated
        with pytest.raises(OutlineAPIError, match="API Error"):
            await create_vpn_key(
                "https://example.com",
                "abcd1234",
                "testuser",
                123456,
                TrafficQuota.GB_30,
                ValidityPeriod.WEEK
            ) 