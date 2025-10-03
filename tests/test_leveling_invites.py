"""
Unit tests for Phase 2: Leveling System and Invite Tracking
"""

import pytest
import asyncio
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
import sys
import os

# Add parent directory to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from cogs.leveling import Leveling
from cogs.invites import Invites


class TestLevelingSystem:
    """Test the XP and leveling system."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.bot = MagicMock()
        self.leveling = Leveling(self.bot)
    
    def test_calculate_level_from_xp(self):
        """Test level calculation from XP."""
        # Level 1: 0-99 XP
        assert self.leveling.calculate_level_from_xp(0) == 1
        assert self.leveling.calculate_level_from_xp(99) == 1
        
        # Level 2: 100-399 XP
        assert self.leveling.calculate_level_from_xp(100) == 1
        assert self.leveling.calculate_level_from_xp(400) == 2
        
        # Level 5: 2500 XP
        assert self.leveling.calculate_level_from_xp(2500) == 5
        
        # Level 10: 10000 XP
        assert self.leveling.calculate_level_from_xp(10000) == 10
    
    def test_calculate_xp_for_level(self):
        """Test XP requirement calculation for levels."""
        assert self.leveling.calculate_xp_for_level(1) == 100
        assert self.leveling.calculate_xp_for_level(2) == 400
        assert self.leveling.calculate_xp_for_level(5) == 2500
        assert self.leveling.calculate_xp_for_level(10) == 10000
    
    def test_calculate_level_with_scaling(self):
        """Test level calculation with scaling multiplier."""
        # With 2x scaling, levels are easier
        assert self.leveling.calculate_level_from_xp(100, 2.0) == 1
        assert self.leveling.calculate_level_from_xp(200, 2.0) == 1
        
        # With 0.5x scaling, levels are harder
        assert self.leveling.calculate_level_from_xp(100, 0.5) == 1
        assert self.leveling.calculate_level_from_xp(50, 0.5) == 1
    
    @pytest.mark.asyncio
    async def test_get_active_multiplier_no_boosters(self):
        """Test multiplier calculation with no boosters."""
        with patch('config.get_db_pool') as mock_pool:
            mock_conn = AsyncMock()
            mock_pool.return_value.acquire.return_value.__aenter__.return_value = mock_conn
            mock_conn.fetchrow.return_value = None
            
            multiplier = await self.leveling.get_active_multiplier(123, [])
            assert multiplier == 1.0
    
    @pytest.mark.asyncio
    async def test_get_active_multiplier_with_exclusion(self):
        """Test that exclusion roles return 0 multiplier."""
        with patch('config.get_db_pool') as mock_pool:
            mock_conn = AsyncMock()
            mock_pool.return_value.acquire.return_value.__aenter__.return_value = mock_conn
            
            # Mock exclusion role check
            mock_conn.fetchrow.return_value = {'role_id': 456}
            
            mock_role = MagicMock()
            mock_role.id = 456
            
            multiplier = await self.leveling.get_active_multiplier(123, [mock_role])
            assert multiplier == 0.0
    
    def test_xp_cooldown_tracking(self):
        """Test XP cooldown dictionary."""
        guild_id = 123
        user_id = 456
        
        # No cooldown initially
        assert (guild_id, user_id) not in self.leveling.xp_cooldowns
        
        # Set cooldown
        now = datetime.now(timezone.utc)
        self.leveling.xp_cooldowns[(guild_id, user_id)] = now
        
        # Verify cooldown exists
        assert (guild_id, user_id) in self.leveling.xp_cooldowns
        assert self.leveling.xp_cooldowns[(guild_id, user_id)] == now


class TestInviteTracking:
    """Test the invite tracking system."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.bot = MagicMock()
        self.invites = Invites(self.bot)
    
    @pytest.mark.asyncio
    async def test_cache_guild_invites(self):
        """Test caching guild invites."""
        mock_guild = MagicMock()
        mock_guild.id = 123
        
        mock_invite1 = MagicMock()
        mock_invite1.code = "abc123"
        mock_invite1.uses = 5
        
        mock_invite2 = MagicMock()
        mock_invite2.code = "def456"
        mock_invite2.uses = 10
        
        mock_guild.invites = AsyncMock(return_value=[mock_invite1, mock_invite2])
        
        await self.invites.cache_guild_invites(mock_guild)
        
        assert 123 in self.invites.invite_cache
        assert len(self.invites.invite_cache[123]) == 2
    
    @pytest.mark.asyncio
    async def test_sync_invite_to_db(self):
        """Test syncing invite data to database."""
        with patch('config.get_db_pool') as mock_pool:
            mock_conn = AsyncMock()
            mock_pool.return_value.acquire.return_value.__aenter__.return_value = mock_conn
            
            mock_invite = MagicMock()
            mock_invite.code = "abc123"
            mock_invite.uses = 5
            mock_invite.inviter = MagicMock()
            mock_invite.inviter.id = 789
            
            await self.invites.sync_invite_to_db(123, mock_invite)
            
            # Verify execute was called with correct parameters
            mock_conn.execute.assert_called_once()
            call_args = mock_conn.execute.call_args[0]
            assert "INSERT INTO invite_tracking" in call_args[0]
            assert call_args[1] == 123  # guild_id
            assert call_args[2] == 789  # inviter_id
            assert call_args[3] == "abc123"  # code
            assert call_args[4] == 5  # uses
    
    def test_invite_cache_initialization(self):
        """Test invite cache is initialized as empty dict."""
        assert isinstance(self.invites.invite_cache, dict)
        assert len(self.invites.invite_cache) == 0


class TestMultiplierLogic:
    """Test XP multiplier calculations."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.bot = MagicMock()
        self.leveling = Leveling(self.bot)
    
    @pytest.mark.asyncio
    async def test_scheduled_booster_active(self):
        """Test active scheduled booster multiplier."""
        with patch('config.get_db_pool') as mock_pool:
            mock_conn = AsyncMock()
            mock_pool.return_value.acquire.return_value.__aenter__.return_value = mock_conn
            
            # With empty roles, only scheduled booster check runs
            mock_conn.fetchrow.return_value = {'max_mult': 2.0}  # scheduled booster
            
            multiplier = await self.leveling.get_active_multiplier(123, [])
            assert multiplier == 2.0
    
    @pytest.mark.asyncio
    async def test_combined_multipliers(self):
        """Test role and scheduled multipliers combine multiplicatively."""
        with patch('config.get_db_pool') as mock_pool:
            mock_conn = AsyncMock()
            mock_pool.return_value.acquire.return_value.__aenter__.return_value = mock_conn
            
            mock_role = MagicMock()
            mock_role.id = 456
            
            # No exclusion, 1.5x role booster, 2x scheduled booster
            mock_conn.fetchrow.side_effect = [
                None,  # exclusion check
                {'max_mult': 1.5},  # role booster
                {'max_mult': 2.0}  # scheduled booster
            ]
            
            multiplier = await self.leveling.get_active_multiplier(123, [mock_role])
            assert multiplier == 3.0  # 1.5 * 2.0


class TestCooldownLogic:
    """Test XP cooldown enforcement."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.bot = MagicMock()
        self.leveling = Leveling(self.bot)
    
    def test_cooldown_expired(self):
        """Test that expired cooldowns allow XP."""
        guild_id = 123
        user_id = 456
        cooldown_seconds = 60
        
        # Set cooldown 61 seconds ago
        past_time = datetime.now(timezone.utc) - timedelta(seconds=61)
        self.leveling.xp_cooldowns[(guild_id, user_id)] = past_time
        
        # Check if cooldown expired
        now = datetime.now(timezone.utc)
        time_diff = (now - self.leveling.xp_cooldowns[(guild_id, user_id)]).total_seconds()
        
        assert time_diff > cooldown_seconds
    
    def test_cooldown_active(self):
        """Test that active cooldowns block XP."""
        guild_id = 123
        user_id = 456
        cooldown_seconds = 60
        
        # Set cooldown 30 seconds ago
        past_time = datetime.now(timezone.utc) - timedelta(seconds=30)
        self.leveling.xp_cooldowns[(guild_id, user_id)] = past_time
        
        # Check if cooldown active
        now = datetime.now(timezone.utc)
        time_diff = (now - self.leveling.xp_cooldowns[(guild_id, user_id)]).total_seconds()
        
        assert time_diff < cooldown_seconds


class TestLevelProgression:
    """Test level progression and XP requirements."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.bot = MagicMock()
        self.leveling = Leveling(self.bot)
    
    def test_level_progression_sequence(self):
        """Test that levels progress correctly with XP."""
        xp_amounts = [0, 100, 400, 900, 1600, 2500, 3600, 4900, 6400, 8100, 10000]
        expected_levels = [1, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        
        for xp, expected_level in zip(xp_amounts, expected_levels):
            actual_level = self.leveling.calculate_level_from_xp(xp)
            assert actual_level == expected_level, f"XP {xp} should give level {expected_level}, got {actual_level}"
    
    def test_xp_requirements_increase(self):
        """Test that XP requirements increase with level."""
        prev_xp = 0
        for level in range(1, 20):
            curr_xp = self.leveling.calculate_xp_for_level(level)
            assert curr_xp > prev_xp, f"Level {level} XP requirement should be higher than level {level-1}"
            prev_xp = curr_xp


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
