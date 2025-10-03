-- Phase 2: Leveling System, Invite Tracking, and Scheduled Boosters
-- Migration 0002_leveling_invites.sql

-- User XP tracking table
CREATE TABLE IF NOT EXISTS user_xp (
    guild_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    xp BIGINT DEFAULT 0,
    level INT DEFAULT 1,
    last_xp_ts TIMESTAMP,
    PRIMARY KEY (guild_id, user_id)
);

CREATE INDEX idx_user_xp_guild_xp ON user_xp(guild_id, xp DESC);

-- XP booster roles (role-based multipliers)
CREATE TABLE IF NOT EXISTS xp_booster_roles (
    guild_id BIGINT NOT NULL,
    role_id BIGINT NOT NULL,
    multiplier FLOAT NOT NULL DEFAULT 1.0,
    is_exclusion BOOLEAN DEFAULT FALSE,
    PRIMARY KEY (guild_id, role_id)
);

-- Scheduled XP boosters (time-based global multipliers)
CREATE TABLE IF NOT EXISTS scheduled_boosters (
    guild_id BIGINT NOT NULL,
    name VARCHAR(255) NOT NULL,
    start_time TIMESTAMP NOT NULL,
    end_time TIMESTAMP NOT NULL,
    multiplier FLOAT NOT NULL DEFAULT 1.0,
    PRIMARY KEY (guild_id, name)
);

CREATE INDEX idx_scheduled_boosters_active ON scheduled_boosters(guild_id, start_time, end_time);

-- Invite tracking
CREATE TABLE IF NOT EXISTS invite_tracking (
    guild_id BIGINT NOT NULL,
    inviter_id BIGINT NOT NULL,
    invite_code VARCHAR(50) NOT NULL,
    uses INT DEFAULT 0,
    successful_joins INT DEFAULT 0,
    PRIMARY KEY (guild_id, invite_code)
);

CREATE INDEX idx_invite_tracking_inviter ON invite_tracking(guild_id, inviter_id, successful_joins DESC);

-- Level roles (auto-assign roles at certain levels)
CREATE TABLE IF NOT EXISTS level_roles (
    guild_id BIGINT NOT NULL,
    role_id BIGINT NOT NULL,
    level_threshold INT NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);

CREATE INDEX idx_level_roles_threshold ON level_roles(guild_id, level_threshold);

-- Add leveling configuration columns to guild_config
ALTER TABLE guild_config
ADD COLUMN IF NOT EXISTS leveling_enabled BOOLEAN DEFAULT TRUE,
ADD COLUMN IF NOT EXISTS message_xp_min INT DEFAULT 25,
ADD COLUMN IF NOT EXISTS message_xp_max INT DEFAULT 50,
ADD COLUMN IF NOT EXISTS message_xp_cooldown INT DEFAULT 60,
ADD COLUMN IF NOT EXISTS reaction_xp_min INT DEFAULT 5,
ADD COLUMN IF NOT EXISTS reaction_xp_max INT DEFAULT 15,
ADD COLUMN IF NOT EXISTS event_xp_min INT DEFAULT 10,
ADD COLUMN IF NOT EXISTS event_xp_max INT DEFAULT 30,
ADD COLUMN IF NOT EXISTS level_scaling_multiplier FLOAT DEFAULT 1.0,
ADD COLUMN IF NOT EXISTS invite_tracking_enabled BOOLEAN DEFAULT FALSE;
