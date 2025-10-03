-- Migration 0001: Initialize moderation and configuration schema

-- Guild configuration table
CREATE TABLE IF NOT EXISTS guild_config (
    guild_id BIGINT PRIMARY KEY,
    welcome_message_enabled BOOLEAN DEFAULT FALSE,
    welcome_channel_id BIGINT,
    auto_mute_enabled BOOLEAN DEFAULT TRUE,
    auto_delete_censored BOOLEAN DEFAULT FALSE,
    mute_duration_minutes INTEGER DEFAULT 15,
    censor_threshold INTEGER DEFAULT 3,
    censor_window_minutes INTEGER DEFAULT 3,
    spam_threshold INTEGER DEFAULT 30,
    spam_window_minutes INTEGER DEFAULT 1,
    mute_message_template TEXT DEFAULT 'You have been muted for {duration} minutes for violating server rules.',
    leave_channel_id BIGINT
);

-- Staff roles table
CREATE TABLE IF NOT EXISTS staff_roles (
    guild_id BIGINT NOT NULL,
    role_id BIGINT NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);

-- Welcome roles table
CREATE TABLE IF NOT EXISTS welcome_roles (
    guild_id BIGINT NOT NULL,
    role_id BIGINT NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);

-- Censored words table
CREATE TABLE IF NOT EXISTS censor_words (
    id SERIAL PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    word TEXT NOT NULL,
    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(guild_id, word)
);

-- Action logs table
CREATE TABLE IF NOT EXISTS action_logs (
    id SERIAL PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    action_type TEXT NOT NULL,
    reason TEXT,
    moderator_id BIGINT,
    metadata JSONB,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Indices for performance
CREATE INDEX IF NOT EXISTS idx_censor_words_guild ON censor_words(guild_id);
CREATE INDEX IF NOT EXISTS idx_action_logs_guild ON action_logs(guild_id);
CREATE INDEX IF NOT EXISTS idx_action_logs_user ON action_logs(user_id);
CREATE INDEX IF NOT EXISTS idx_action_logs_created ON action_logs(created_at);
