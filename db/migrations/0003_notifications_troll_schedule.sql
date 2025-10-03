-- Phase 3 Migration: YouTube notifications, troll mode, and scheduled messages
-- Run with: psql "$DATABASE_URL" -f db/migrations/0003_notifications_troll_schedule.sql

CREATE TABLE IF NOT EXISTS youtube_notifs (
  guild_id BIGINT,
  name TEXT,
  yt_channel_id TEXT,
  message_template TEXT,
  target_channel_id BIGINT,
  last_video_id TEXT,
  PRIMARY KEY (guild_id, name)
);

CREATE TABLE IF NOT EXISTS troll_config (
  guild_id BIGINT PRIMARY KEY,
  enabled BOOLEAN DEFAULT FALSE,
  cooldown_minutes INT DEFAULT 5,
  keywords TEXT[],
  last_troll_time TIMESTAMP WITH TIME ZONE
);

CREATE TABLE IF NOT EXISTS scheduled_messages (
  guild_id BIGINT,
  name TEXT,
  channel_id BIGINT,
  message TEXT,
  image_url TEXT,
  scheduled_ts TIMESTAMP WITH TIME ZONE,
  created_by BIGINT,
  PRIMARY KEY (guild_id, name)
);

CREATE INDEX IF NOT EXISTS idx_youtube_notifs_guild ON youtube_notifs(guild_id);
CREATE INDEX IF NOT EXISTS idx_scheduled_messages_time ON scheduled_messages(scheduled_ts);
CREATE INDEX IF NOT EXISTS idx_troll_config_enabled ON troll_config(guild_id, enabled);
