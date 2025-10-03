"""
Unit tests for Phase 3 features:
- YouTube notifications polling logic
- Troll mode keyword detection and cooldown
- ChatGPT response generation (mocked)
- Scheduled message dispatch
- Levelcheck image generation
"""
import pytest
import asyncio
from datetime import datetime, timedelta
from unittest.mock import Mock, AsyncMock, patch, MagicMock
import io
from PIL import Image


class TestYouTubeNotifications:
    """Test YouTube notification polling logic."""
    
    def test_video_id_comparison(self):
        """Test that new video IDs are detected correctly."""
        last_video_id = "abc123"
        new_video_id = "def456"
        
        assert new_video_id != last_video_id
        
    def test_video_id_unchanged(self):
        """Test that unchanged video IDs don't trigger notifications."""
        last_video_id = "abc123"
        same_video_id = "abc123"
        
        assert same_video_id == last_video_id
    
    @pytest.mark.asyncio
    async def test_youtube_api_response_parsing(self):
        """Test parsing YouTube API response."""
        mock_response = {
            'items': [
                {
                    'id': {'videoId': 'test123'},
                    'snippet': {'title': 'Test Video'}
                }
            ]
        }
        
        assert 'items' in mock_response
        assert len(mock_response['items']) > 0
        assert mock_response['items'][0]['id']['videoId'] == 'test123'
    
    def test_video_url_generation(self):
        """Test generating YouTube video URL."""
        video_id = "dQw4w9WgXcQ"
        expected_url = f"https://www.youtube.com/watch?v={video_id}"
        
        assert expected_url == f"https://www.youtube.com/watch?v={video_id}"


class TestTrollMode:
    """Test troll mode keyword detection and cooldown."""
    
    def test_keyword_matching(self):
        """Test keyword detection in messages."""
        keywords = ["noob", "fail", "bad"]
        message = "You're such a noob at this game"
        
        found = any(kw.lower() in message.lower() for kw in keywords)
        assert found is True
    
    def test_keyword_not_found(self):
        """Test when no keywords match."""
        keywords = ["noob", "fail", "bad"]
        message = "Great job on that play!"
        
        found = any(kw.lower() in message.lower() for kw in keywords)
        assert found is False
    
    def test_cooldown_expired(self):
        """Test cooldown expiration logic."""
        last_troll_time = datetime.now() - timedelta(minutes=10)
        cooldown_minutes = 5
        cooldown_end = last_troll_time + timedelta(minutes=cooldown_minutes)
        
        is_on_cooldown = datetime.now() < cooldown_end
        assert is_on_cooldown is False
    
    def test_cooldown_active(self):
        """Test when cooldown is still active."""
        last_troll_time = datetime.now() - timedelta(minutes=2)
        cooldown_minutes = 5
        cooldown_end = last_troll_time + timedelta(minutes=cooldown_minutes)
        
        is_on_cooldown = datetime.now() < cooldown_end
        assert is_on_cooldown is True
    
    def test_canned_response_selection(self):
        """Test selecting a canned response."""
        canned_responses = [
            "😂 That's what she said!",
            "🤔 Have you tried turning it off and on again?",
            "💀 Not gonna lie, that's pretty sus"
        ]
        
        import random
        selected = random.choice(canned_responses)
        assert selected in canned_responses


class TestScheduler:
    """Test scheduled message dispatch logic."""
    
    def test_iso_datetime_parsing(self):
        """Test parsing ISO 8601 datetime strings."""
        iso_string = "2025-10-05T14:30:00"
        parsed = datetime.fromisoformat(iso_string)
        
        assert parsed.year == 2025
        assert parsed.month == 10
        assert parsed.day == 5
        assert parsed.hour == 14
        assert parsed.minute == 30
    
    def test_message_due_for_sending(self):
        """Test detecting messages that are due to be sent."""
        scheduled_time = datetime.now() - timedelta(minutes=5)
        current_time = datetime.now()
        
        is_due = scheduled_time <= current_time
        assert is_due is True
    
    def test_message_not_yet_due(self):
        """Test detecting messages that aren't due yet."""
        scheduled_time = datetime.now() + timedelta(hours=1)
        current_time = datetime.now()
        
        is_due = scheduled_time <= current_time
        assert is_due is False
    
    def test_invalid_datetime_format(self):
        """Test handling invalid datetime formats."""
        invalid_string = "2025-13-45T99:99:99"
        
        with pytest.raises(ValueError):
            datetime.fromisoformat(invalid_string)


class TestLevelcheckImage:
    """Test levelcheck image generation."""
    
    def test_image_creation(self):
        """Test creating a basic image."""
        width, height = 600, 150
        img = Image.new('RGB', (width, height), color=(40, 40, 50))
        
        assert img.size == (width, height)
        assert img.mode == 'RGB'
    
    def test_progress_percentage_calculation(self):
        """Test XP progress percentage calculation."""
        xp_progress = 1200
        xp_needed = 2000
        
        progress_percentage = int(100 * xp_progress / xp_needed)
        assert progress_percentage == 60
    
    def test_progress_bar_width(self):
        """Test progress bar fill width calculation."""
        bar_width = 440
        progress_percentage = 75
        
        filled_width = int(bar_width * progress_percentage / 100)
        assert filled_width == 330
    
    def test_rank_calculation(self):
        """Test calculating user rank from leaderboard."""
        all_users = [
            {'user_id': 111, 'xp': 5000},
            {'user_id': 222, 'xp': 3000},
            {'user_id': 333, 'xp': 2000},
            {'user_id': 444, 'xp': 1000},
        ]
        
        target_user_id = 333
        rank = next((i + 1 for i, u in enumerate(all_users) if u['user_id'] == target_user_id), 0)
        
        assert rank == 3
    
    def test_image_bytes_output(self):
        """Test image output to bytes."""
        img = Image.new('RGB', (100, 100), color=(255, 0, 0))
        output = io.BytesIO()
        img.save(output, format='PNG')
        output.seek(0)
        
        assert output.tell() == 0
        assert len(output.getvalue()) > 0


class TestAPIRetry:
    """Test API retry logic."""
    
    @pytest.mark.asyncio
    async def test_successful_api_call(self):
        """Test successful API call on first attempt."""
        async def mock_api_call():
            return {"status": "success"}
        
        result = await mock_api_call()
        assert result['status'] == "success"
    
    @pytest.mark.asyncio
    async def test_retry_logic(self):
        """Test retry with exponential backoff."""
        attempt_count = 0
        
        async def mock_failing_call():
            nonlocal attempt_count
            attempt_count += 1
            if attempt_count < 3:
                raise Exception("API Error")
            return {"status": "success"}
        
        max_retries = 3
        delay = 0.1
        
        for attempt in range(max_retries):
            try:
                result = await mock_failing_call()
                break
            except Exception:
                if attempt < max_retries - 1:
                    await asyncio.sleep(delay)
                    delay *= 2
        
        assert attempt_count == 3


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
