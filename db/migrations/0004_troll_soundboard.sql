-- Phase 3.1 Migration: Troll mode voice soundboard
-- Run with: psql "$DATABASE_URL" -f db/migrations/0004_troll_soundboard.sql

CREATE TABLE IF NOT EXISTS troll_soundboard (
  guild_id BIGINT,
  name TEXT,
  file_path TEXT NOT NULL,
  file_size INT NOT NULL,
  added_by BIGINT NOT NULL,
  added_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  PRIMARY KEY (guild_id, name)
);

CREATE INDEX IF NOT EXISTS idx_troll_soundboard_guild ON troll_soundboard(guild_id);
