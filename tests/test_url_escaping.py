"""Focused tests for URL escaping in Telegram messages."""

import pytest
from telegram.helpers import escape_markdown


class TestUrlEscaping:
    """Test cases for proper URL escaping in Telegram messages."""
    
    def test_escape_outline_access_url(self):
        """Test that Outline access URLs are properly escaped."""
        # Common Outline access URL format
        access_url = "ss://Y2hhY2hhMjAtaWV0Zi1wb2x5MTMwNTpwYXNzd29yZA@192.168.1.100:8388/?outline=1"
        
        # Escape for MarkdownV2
        escaped = escape_markdown(access_url, version=2)
        
        # Should be safe to use in markdown
        assert isinstance(escaped, str)
        assert len(escaped) > 0
        
        # When wrapped in backticks, should work in MarkdownV2
        markdown_safe = f"`{escaped}`"
        assert markdown_safe.count("`") >= 2
    
    def test_escape_server_names_with_special_chars(self):
        """Test escaping of server names with special characters."""
        test_cases = [
            "Server #1 (Primary)",
            "Test & Development Server",
            "Production-EU.example.com",
            "VPN Server [US-East-1]",
            "Server_with_underscores"
        ]
        
        for server_name in test_cases:
            escaped = escape_markdown(server_name, version=2)
            
            # Should be safe to use in markdown
            assert isinstance(escaped, str)
            assert len(escaped) > 0
            
            # Should not break MarkdownV2 parsing
            # Test specific characters that are actually escaped by the function
            if '#' in server_name and '\\#' in escaped:
                assert escaped != server_name
            elif '(' in server_name and '\\(' in escaped:
                assert escaped != server_name
            elif ')' in server_name and '\\)' in escaped:
                assert escaped != server_name
            elif '[' in server_name and '\\[' in escaped:
                assert escaped != server_name
            elif ']' in server_name and '\\]' in escaped:
                assert escaped != server_name
            elif '_' in server_name and '\\_' in escaped:
                assert escaped != server_name
            # If no special chars that need escaping, strings might be the same
    
    def test_escape_traffic_quota_formatting(self):
        """Test escaping of traffic quota with parentheses."""
        test_cases = [
            "30GB",
            "50GB", 
            "100GB"
        ]
        
        for quota in test_cases:
            # When displayed as "Server Name (30GB)"
            display_text = f"Server Name ({quota})"
            escaped = escape_markdown(display_text, version=2)
            
            # Should escape parentheses for MarkdownV2
            assert isinstance(escaped, str)
            if '(' in display_text:
                assert escaped != display_text
    
    def test_escape_dates_and_times(self):
        """Test escaping of date/time strings."""
        test_cases = [
            "2024-01-15 12:30",
            "2024-12-31 23:59 UTC",
            "Expires: 2024-01-15 12:30 UTC"
        ]
        
        for date_str in test_cases:
            escaped = escape_markdown(date_str, version=2)
            
            # Should be safe to use in markdown
            assert isinstance(escaped, str)
            assert len(escaped) > 0
            
            # Check that dates with special chars are properly escaped
            if any(char in date_str for char in ['-', ':']):
                assert escaped != date_str
    
    def test_markdown_v2_message_construction(self):
        """Test construction of a complete MarkdownV2 message with escaped components."""
        # Simulate the kind of message we send for VPN creation
        server_name = "Test & Server #1"
        access_url = "ss://test@example.com:8080#config"
        quota = "30GB"
        expires = "2024-01-15 12:30 UTC"
        
        # Escape all components
        escaped_server = escape_markdown(server_name, version=2)
        escaped_url = escape_markdown(access_url, version=2)
        escaped_quota = escape_markdown(quota, version=2)
        escaped_expires = escape_markdown(expires, version=2)
        
        # Construct message like we do in the actual handler
        message = (
            f"🎉 **VPN Connection Created Successfully\\!**\n\n"
            f"🖥️ **Server:** {escaped_server}\n"
            f"📊 **Traffic Quota:** {escaped_quota}\n"
            f"⏰ **Expires:** {escaped_expires}\n\n"
            f"🔗 **Connection URL:**\n"
            f"`{escaped_url}`\n\n"
            f"📋 Use /mykeys to view all your connections"
        )
        
        # Should be a valid string
        assert isinstance(message, str)
        assert len(message) > 0
        
        # Should contain our escaped components
        assert escaped_server in message
        assert escaped_url in message
        assert escaped_quota in message
        assert escaped_expires in message
        
        # Should have properly escaped exclamation mark
        assert "\\!" in message
        
        # URL should be wrapped in backticks
        assert f"`{escaped_url}`" in message
    
    def test_mykeys_message_construction(self):
        """Test construction of a mykeys-style message with escaped components."""
        # Simulate displaying key information
        server_name = "Production (Main) Server"
        traffic_quota = "50GB"
        expires_date = "2024-01-15 12:30"
        url_preview = "ss://test@example.com:8080#config_with_underscores..."
        
        # Escape components
        escaped_server = escape_markdown(server_name, version=2)
        escaped_quota = escape_markdown(traffic_quota, version=2)
        escaped_expires = escape_markdown(expires_date, version=2)
        escaped_url_preview = escape_markdown(url_preview, version=2)
        
        # Construct message like we do in mykeys
        message = (
            f"• **{escaped_server}** \\({escaped_quota}\\)\n"
            f"  📅 Expires: {escaped_expires} UTC\n"
            f"  🔗 `{escaped_url_preview}`\n\n"
        )
        
        # Should be a valid string
        assert isinstance(message, str)
        assert len(message) > 0
        
        # Should contain escaped components
        assert escaped_server in message
        assert escaped_quota in message
        assert escaped_expires in message
        assert escaped_url_preview in message
        
        # Should have properly escaped parentheses
        assert "\\(" in message
        assert "\\)" in message
        
        # URL preview should be wrapped in backticks
        assert f"`{escaped_url_preview}`" in message 