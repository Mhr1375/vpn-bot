"""Outline VPN API client for managing access keys."""

import json
import logging
from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .models import TrafficQuota, ValidityPeriod

logger = logging.getLogger(__name__)


class OutlineAPIError(Exception):
    """Exception raised for Outline API errors."""
    pass


class OutlineClient:
    """Client for interacting with Outline VPN server API."""
    
    def __init__(self, api_url: str, cert_sha256: str):
        """Initialize the Outline client.
        
        Args:
            api_url: The API URL of the Outline server
            cert_sha256: SHA256 fingerprint of the server certificate
        """
        self.api_url = api_url.rstrip('/')
        self.cert_sha256 = cert_sha256
        self.session = self._create_session()
    
    def _create_session(self) -> requests.Session:
        """Create a requests session with proper configuration."""
        session = requests.Session()
        
        # Configure retries
        retry_strategy = Retry(
            total=3,
            status_forcelist=[429, 500, 502, 503, 504],
            backoff_factor=1
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        
        # Set timeout
        session.timeout = 30
        
        # For HTTPS, we need to verify the certificate fingerprint
        # Note: In production, you'd implement proper cert pinning
        if self.api_url.startswith('https://'):
            session.verify = False  # Disable default verification
            # TODO: Implement proper certificate fingerprint verification
            import urllib3
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        
        return session
    
    def create_access_key(self) -> Tuple[int, str]:
        """Create a new access key on the Outline server.
        
        Returns:
            Tuple of (key_id, access_url)
            
        Raises:
            OutlineAPIError: If the API request fails
        """
        try:
            response = self.session.post(f"{self.api_url}/access-keys")
            response.raise_for_status()
            
            data = response.json()
            key_id = data['id']
            access_url = data['accessUrl']
            
            logger.info(f"Created access key {key_id}")
            return key_id, access_url
            
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to create access key: {e}")
            raise OutlineAPIError(f"Failed to create access key: {e}")
        except (KeyError, ValueError) as e:
            logger.error(f"Invalid response format: {e}")
            raise OutlineAPIError(f"Invalid response from server: {e}")
    
    def set_key_name(self, key_id: int, name: str) -> None:
        """Set a human-readable name for an access key.
        
        Args:
            key_id: The ID of the access key
            name: The name to set
            
        Raises:
            OutlineAPIError: If the API request fails
        """
        try:
            data = {"name": name}
            response = self.session.put(
                f"{self.api_url}/access-keys/{key_id}/name",
                json=data
            )
            response.raise_for_status()
            logger.info(f"Set name for key {key_id}: {name}")
            
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to set key name: {e}")
            raise OutlineAPIError(f"Failed to set key name: {e}")
    
    def set_data_limit(self, key_id: int, limit_bytes: int) -> None:
        """Set data limit for an access key.
        
        Args:
            key_id: The ID of the access key
            limit_bytes: Data limit in bytes
            
        Raises:
            OutlineAPIError: If the API request fails
        """
        try:
            data = {"limit": {"bytes": limit_bytes}}
            response = self.session.put(
                f"{self.api_url}/access-keys/{key_id}/data-limit",
                json=data
            )
            response.raise_for_status()
            logger.info(f"Set data limit for key {key_id}: {limit_bytes} bytes")
            
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to set data limit: {e}")
            raise OutlineAPIError(f"Failed to set data limit: {e}")
    
    def delete_access_key(self, key_id: int) -> None:
        """Delete an access key from the Outline server.
        
        Args:
            key_id: The ID of the access key to delete
            
        Raises:
            OutlineAPIError: If the API request fails
        """
        try:
            response = self.session.delete(f"{self.api_url}/access-keys/{key_id}")
            response.raise_for_status()
            logger.info(f"Deleted access key {key_id}")
            
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to delete access key: {e}")
            raise OutlineAPIError(f"Failed to delete access key: {e}")
    
    def get_access_keys(self) -> Dict:
        """Get all access keys from the server.
        
        Returns:
            Dictionary containing access keys information
            
        Raises:
            OutlineAPIError: If the API request fails
        """
        try:
            response = self.session.get(f"{self.api_url}/access-keys")
            response.raise_for_status()
            
            data = response.json()
            logger.debug(f"Retrieved {len(data.get('accessKeys', []))} access keys")
            return data
            
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to get access keys: {e}")
            raise OutlineAPIError(f"Failed to get access keys: {e}")
    
    def get_data_usage(self) -> Dict:
        """Get data usage metrics for all keys.
        
        Returns:
            Dictionary containing data usage information
            
        Raises:
            OutlineAPIError: If the API request fails
        """
        try:
            response = self.session.get(f"{self.api_url}/metrics/transfer")
            response.raise_for_status()
            
            data = response.json()
            logger.debug("Retrieved data usage metrics")
            return data
            
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to get data usage: {e}")
            raise OutlineAPIError(f"Failed to get data usage: {e}")


def get_quota_bytes(quota: TrafficQuota) -> int:
    """Convert traffic quota enum to bytes.
    
    Args:
        quota: Traffic quota enum value
        
    Returns:
        Quota in bytes
    """
    quota_map = {
        TrafficQuota.GB_30: 30 * 1024 * 1024 * 1024,  # 30 GB
        TrafficQuota.GB_50: 50 * 1024 * 1024 * 1024,  # 50 GB
        TrafficQuota.GB_100: 100 * 1024 * 1024 * 1024,  # 100 GB
    }
    return quota_map[quota]


def get_validity_timedelta(validity: ValidityPeriod) -> timedelta:
    """Convert validity period enum to timedelta.
    
    Args:
        validity: Validity period enum value
        
    Returns:
        Timedelta representing the validity period
    """
    validity_map = {
        ValidityPeriod.WEEK: timedelta(weeks=1),
        ValidityPeriod.MONTH: timedelta(days=30),  # Approximate month
    }
    return validity_map[validity]


def generate_key_name(username: str, user_id: int, expires_at: datetime) -> str:
    """Generate a human-readable name for an access key.
    
    Args:
        username: Telegram username (without @)
        user_id: Telegram user ID
        expires_at: Expiration datetime
        
    Returns:
        Human-readable key name
    """
    expires_str = expires_at.strftime("%Y-%m-%d")
    if username:
        return f"{username}_{user_id}_{expires_str}"
    return f"user_{user_id}_{expires_str}"


async def create_vpn_key(
    api_url: str,
    cert_sha256: str,
    username: Optional[str],
    user_id: int,
    quota: TrafficQuota,
    validity: ValidityPeriod
) -> Tuple[int, str, datetime]:
    """Create a VPN access key with all required settings.
    
    Args:
        api_url: Outline server API URL
        cert_sha256: Server certificate SHA256 fingerprint
        username: Telegram username (optional)
        user_id: Telegram user ID
        quota: Traffic quota
        validity: Validity period
        
    Returns:
        Tuple of (outline_key_id, access_url, expires_at)
        
    Raises:
        OutlineAPIError: If any API operation fails
    """
    client = OutlineClient(api_url, cert_sha256)
    
    # Create the access key
    outline_key_id, access_url = client.create_access_key()
    
    # Calculate expiration date
    expires_at = datetime.utcnow() + get_validity_timedelta(validity)
    
    # Set human-readable name
    key_name = generate_key_name(username, user_id, expires_at)
    client.set_key_name(outline_key_id, key_name)
    
    # Set data limit
    quota_bytes = get_quota_bytes(quota)
    client.set_data_limit(outline_key_id, quota_bytes)
    
    return outline_key_id, access_url, expires_at


async def delete_vpn_key(api_url: str, cert_sha256: str, key_id: int) -> None:
    """Delete a VPN access key from the server.
    
    Args:
        api_url: Outline server API URL
        cert_sha256: Server certificate SHA256 fingerprint
        key_id: Outline key ID to delete
        
    Raises:
        OutlineAPIError: If the API operation fails
    """
    client = OutlineClient(api_url, cert_sha256)
    client.delete_access_key(key_id) 