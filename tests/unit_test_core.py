"""
Unit tests for core moderation logic.
Tests censor counter, spam counter, and mute scheduling behavior.
"""
import pytest
from datetime import datetime, timedelta
from unittest.mock import Mock, AsyncMock, patch, MagicMock
from collections import defaultdict
from cogs.moderation import Moderation


@pytest.fixture
def moderation_cog():
    """Create a Moderation cog instance for testing."""
    mock_bot = Mock()
    mock_bot.get_guild = Mock(return_value=None)
    
    # Create cog without starting scheduler
    with patch('cogs.moderation.AsyncIOScheduler') as mock_scheduler_class:
        mock_scheduler = MagicMock()
        mock_scheduler_class.return_value = mock_scheduler
        cog = Moderation(mock_bot)
    
    return cog


class TestCensorCounter:
    """Test censor violation tracking with sliding window."""
    
    def test_first_violation_no_threshold(self, moderation_cog):
        """Test that first violation doesn't trigger threshold."""
        result = moderation_cog.check_censor_violations(
            guild_id=123,
            user_id=456,
            threshold=3,
            window_minutes=5
        )
        assert result is False
    
    def test_threshold_exceeded(self, moderation_cog):
        """Test that threshold is exceeded after enough violations."""
        guild_id = 123
        user_id = 456
        threshold = 3
        window_minutes = 5
        
        # Add violations
        for _ in range(threshold - 1):
            result = moderation_cog.check_censor_violations(guild_id, user_id, threshold, window_minutes)
            assert result is False
        
        # Last one should exceed threshold
        result = moderation_cog.check_censor_violations(guild_id, user_id, threshold, window_minutes)
        assert result is True
    
    def test_sliding_window_cleanup(self, moderation_cog):
        """Test that old violations are cleaned up."""
        guild_id = 123
        user_id = 456
        threshold = 3
        window_minutes = 5
        
        # Add old violations
        old_time = datetime.now() - timedelta(minutes=10)
        moderation_cog.user_violations[guild_id][user_id] = [
            (old_time, 'censor'),
            (old_time, 'censor')
        ]
        
        # Check violation (should clean old ones)
        result = moderation_cog.check_censor_violations(guild_id, user_id, threshold, window_minutes)
        
        # Only current violation should remain
        assert len(moderation_cog.user_violations[guild_id][user_id]) == 1
        assert result is False
    
    def test_multiple_users_isolated(self, moderation_cog):
        """Test that violations are tracked per user."""
        guild_id = 123
        user1_id = 456
        user2_id = 789
        threshold = 3
        window_minutes = 5
        
        # User 1 has 2 violations
        moderation_cog.check_censor_violations(guild_id, user1_id, threshold, window_minutes)
        moderation_cog.check_censor_violations(guild_id, user1_id, threshold, window_minutes)
        
        # User 2's first violation shouldn't trigger
        result = moderation_cog.check_censor_violations(guild_id, user2_id, threshold, window_minutes)
        assert result is False


class TestSpamCounter:
    """Test spam detection with sliding window."""
    
    def test_first_message_no_spam(self, moderation_cog):
        """Test that first message doesn't trigger spam."""
        result = moderation_cog.check_spam(
            guild_id=123,
            user_id=456,
            threshold=30,
            window_minutes=1
        )
        assert result is False
    
    def test_spam_threshold_exceeded(self, moderation_cog):
        """Test that spam threshold is exceeded."""
        guild_id = 123
        user_id = 456
        threshold = 5
        window_minutes = 1
        
        # Send messages up to threshold
        for _ in range(threshold - 1):
            result = moderation_cog.check_spam(guild_id, user_id, threshold, window_minutes)
            assert result is False
        
        # Last one should trigger spam detection
        result = moderation_cog.check_spam(guild_id, user_id, threshold, window_minutes)
        assert result is True
    
    def test_spam_window_cleanup(self, moderation_cog):
        """Test that old messages are removed from spam counter."""
        guild_id = 123
        user_id = 456
        threshold = 5
        window_minutes = 1
        
        # Add old timestamps
        old_time = datetime.now() - timedelta(minutes=5)
        moderation_cog.spam_counters[guild_id][user_id] = [
            old_time,
            old_time,
            old_time,
            old_time
        ]
        
        # Check spam (should clean old entries)
        result = moderation_cog.check_spam(guild_id, user_id, threshold, window_minutes)
        
        # Only current message should remain
        assert len(moderation_cog.spam_counters[guild_id][user_id]) == 1
        assert result is False
    
    def test_multiple_guilds_isolated(self, moderation_cog):
        """Test that spam counters are isolated per guild."""
        guild1_id = 111
        guild2_id = 222
        user_id = 456
        threshold = 3
        window_minutes = 1
        
        # Guild 1: 2 messages
        moderation_cog.check_spam(guild1_id, user_id, threshold, window_minutes)
        moderation_cog.check_spam(guild1_id, user_id, threshold, window_minutes)
        
        # Guild 2: first message shouldn't trigger
        result = moderation_cog.check_spam(guild2_id, user_id, threshold, window_minutes)
        assert result is False


class TestMuteScheduling:
    """Test mute and unmute scheduling behavior."""
    
    @pytest.mark.asyncio
    async def test_mute_user_creates_role(self, moderation_cog):
        """Test that muting a user creates a Muted role if needed."""
        mock_guild = Mock()
        mock_guild.id = 123
        mock_guild.roles = []
        mock_guild.channels = []
        
        mock_role = Mock()
        mock_role.name = "Muted"
        mock_guild.create_role = AsyncMock(return_value=mock_role)
        
        mock_member = Mock()
        mock_member.id = 456
        mock_member.roles = []
        mock_member.send = AsyncMock()
        mock_member.add_roles = AsyncMock()
        
        # Mock database with proper async context manager
        with patch('config.get_db_pool') as mock_pool:
            mock_conn = AsyncMock()
            mock_conn.fetchrow = AsyncMock(return_value={
                'mute_message_template': 'You are muted for {duration} minutes.',
                'mute_duration_minutes': 15
            })
            mock_conn.execute = AsyncMock()
            
            mock_acquire = AsyncMock()
            mock_acquire.__aenter__ = AsyncMock(return_value=mock_conn)
            mock_acquire.__aexit__ = AsyncMock(return_value=False)
            mock_pool.return_value.acquire.return_value = mock_acquire
            
            await moderation_cog.mute_user(mock_guild, mock_member, 15, "Test reason")
        
        # Verify role was created
        mock_guild.create_role.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_unmute_removes_role(self, moderation_cog):
        """Test that unmuting removes the Muted role."""
        mock_guild = Mock()
        mock_guild.id = 123
        
        mock_role = Mock()
        mock_role.name = "Muted"
        mock_guild.roles = [mock_role]
        
        mock_member = Mock()
        mock_member.id = 456
        mock_member.roles = [mock_role]
        mock_member.remove_roles = AsyncMock()
        
        mock_guild.get_member = Mock(return_value=mock_member)
        moderation_cog.bot.get_guild = Mock(return_value=mock_guild)
        
        # Mock database with proper async context manager
        with patch('config.get_db_pool') as mock_pool:
            mock_conn = AsyncMock()
            mock_conn.execute = AsyncMock()
            
            mock_acquire = AsyncMock()
            mock_acquire.__aenter__ = AsyncMock(return_value=mock_conn)
            mock_acquire.__aexit__ = AsyncMock(return_value=False)
            mock_pool.return_value.acquire.return_value = mock_acquire
            
            await moderation_cog.unmute_user(123, 456)
        
        # Verify role was removed
        mock_member.remove_roles.assert_called_once()


class TestPermissions:
    """Test staff permission checking."""
    
    @pytest.mark.asyncio
    async def test_admin_is_staff(self, moderation_cog):
        """Test that administrators are considered staff."""
        mock_ctx = Mock()
        mock_ctx.guild = Mock()
        mock_ctx.guild.id = 123
        
        mock_permissions = Mock()
        mock_permissions.administrator = True
        mock_ctx.author.guild_permissions = mock_permissions
        
        result = await moderation_cog.is_staff(mock_ctx)
        assert result is True
    
    @pytest.mark.asyncio
    async def test_staff_role_is_staff(self, moderation_cog):
        """Test that members with staff roles are considered staff."""
        mock_ctx = Mock()
        mock_ctx.guild = Mock()
        mock_ctx.guild.id = 123
        
        mock_permissions = Mock()
        mock_permissions.administrator = False
        mock_ctx.author.guild_permissions = mock_permissions
        
        mock_role = Mock()
        mock_role.id = 999
        mock_ctx.author.roles = [mock_role]
        
        # Mock database to return staff role with proper async context manager
        with patch('config.get_db_pool') as mock_pool:
            mock_conn = AsyncMock()
            mock_conn.fetch = AsyncMock(return_value=[{'role_id': 999}])
            
            mock_acquire = AsyncMock()
            mock_acquire.__aenter__ = AsyncMock(return_value=mock_conn)
            mock_acquire.__aexit__ = AsyncMock(return_value=False)
            mock_pool.return_value.acquire.return_value = mock_acquire
            
            result = await moderation_cog.is_staff(mock_ctx)
        
        assert result is True
    
    @pytest.mark.asyncio
    async def test_regular_user_not_staff(self, moderation_cog):
        """Test that regular users are not considered staff."""
        mock_ctx = Mock()
        mock_ctx.guild = Mock()
        mock_ctx.guild.id = 123
        
        mock_permissions = Mock()
        mock_permissions.administrator = False
        mock_ctx.author.guild_permissions = mock_permissions
        
        mock_role = Mock()
        mock_role.id = 888
        mock_ctx.author.roles = [mock_role]
        
        # Mock database with no staff roles and proper async context manager
        with patch('config.get_db_pool') as mock_pool:
            mock_conn = AsyncMock()
            mock_conn.fetch = AsyncMock(return_value=[])
            
            mock_acquire = AsyncMock()
            mock_acquire.__aenter__ = AsyncMock(return_value=mock_conn)
            mock_acquire.__aexit__ = AsyncMock(return_value=False)
            mock_pool.return_value.acquire.return_value = mock_acquire
            
            result = await moderation_cog.is_staff(mock_ctx)
        
        assert result is False


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
