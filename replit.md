# Discord Moderation Bot - Excalium

## Overview
Excalium is a comprehensive Discord bot designed for the "Excalium" server. Its primary purpose is to enhance server management and user engagement through features like member welcome messages with role assignment, robust auto-moderation (censorship, spam detection, auto-muting), an XP/leveling system, scheduled messaging, and AI-powered commands. The bot is built with a configurable, permission-based system, allowing administrators and designated staff to manage all bot functionalities via Discord commands. The project's ambition is to provide a highly customizable and scalable moderation and engagement tool.

## Recent Changes
**October 4, 2025** - Welcome/leave message customization and permission-filtered help:
- Added configurable welcome/leave messages with placeholder support ({server_name}, {user_mention}, {user_name})
- New commands: !setwelcomemessage, !setleavechannel, !setleavemessage
- Implemented permission-filtered !help command (shows only accessible commands to users, marks staff commands with ✨)
- Fixed on_member_remove SQL syntax error using subquery approach
- Updated deployment configuration to Reserved VM (proper deployment type for Discord bots)

**October 3, 2025** - Levelcheck improvements and voice troll mode:
- Enhanced levelcheck image: 3x larger fonts, 20% narrower layout, green gradient progress bar
- Fixed negative XP display bug with safeguards preventing negative XP/multipliers throughout the system
- Added voice troll mode with soundboard (requires non-Replit hosting for UDP support)
- Installed PyNaCl and FFmpeg for Discord voice support
- Created troll_soundboard database table and troll_sounds directory for audio file storage
- Implemented voice joining and audio playback with thread-safe callbacks and timeout protection
- Added three new commands: !trollsoundboardadd, !trollsoundboardremove, !trollsoundboard
- **Note**: Voice features timeout on Replit due to UDP/NAT restrictions - requires deployment to Railway, Fly.io, AWS, or VPS for full voice support

## User Preferences
Preferred communication style: Simple, everyday language.

## System Architecture

### Bot Framework
The bot is built using `discord.py v2.x` with a modular cog-based architecture for clear feature separation. It utilizes `PostgreSQL` with `asyncpg` for asynchronous database operations and `APScheduler` for managing delayed and scheduled tasks. Testing is performed with `pytest` and `pytest-asyncio`.

### Key Features and Implementations
- **Moderation System**: Includes configurable censored word filtering, spam detection with auto-muting, customizable mute durations, and comprehensive action logging.
- **XP/Leveling System**: Tracks user XP and levels based on messages, reactions, and events. Features include booster role multipliers, scheduled XP boosters, and level-based role rewards.
- **Invite Tracking**: Attributes new members to their inviters and provides invite leaderboards.
- **YouTube Notifications**: Polls the YouTube Data API for new videos from specified channels and posts notifications to Discord channels.
- **Troll Mode**: Integrates ChatGPT for dynamic, keyword-triggered troll responses with configurable cooldowns. Features voice support - bot can join voice channels and play random soundboard audio files when troll mode triggers.
- **Scheduled Messaging**: Allows staff to schedule messages, including embeds and images, for automatic dispatch at specific times.
- **Visual Levelcheck**: Generates visual images for level checks.
- **Configuration Management**: All major bot behaviors are configurable via Discord commands and stored in the database, allowing for per-guild customization.
- **Permissions**: A role-based permission model differentiates between regular members, staff (administrators or designated roles), and bot administrators.

### Database Schema
The database schema includes tables for:
- `guild_config`: Stores guild-specific settings like welcome messages, moderation thresholds, and leveling parameters.
- `staff_roles`, `welcome_roles`, `censor_words`, `action_logs`: Support core moderation functionalities.
- `user_xp`, `xp_booster_roles`, `scheduled_boosters`, `invite_tracking`, `level_roles`: Implement the XP/leveling and invite tracking systems.
- `youtube_notifs`, `troll_config`, `troll_soundboard`, `scheduled_messages`: Support YouTube notifications, troll mode with voice soundboard, and scheduled messages.

### Error Handling
- **Rate Limiting**: Implements exponential backoff for Discord API 429 errors.
- **Database Resilience**: Uses connection pooling and parameterized queries.
- **Discord API Errors**: Includes safe wrappers for Discord operations and handles permission errors gracefully.

### UI/UX Decisions
The bot emphasizes command-line interaction within Discord. Visual elements are generated for features like level checks using libraries such as Pillow.

## External Dependencies

### Python Packages
- `discord.py`: Discord API interaction.
- `asyncpg`: Asynchronous PostgreSQL driver.
- `apscheduler`: Task scheduling.
- `aiohttp`: Asynchronous HTTP client/server.
- `python-dotenv`: Environment variable management.
- `Pillow`: Image processing for visual level checks.
- `openai`: ChatGPT integration for troll mode responses.
- `PyNaCl`: Voice support for Discord audio playback.

### System Dependencies
- `FFmpeg`: Audio encoding/decoding for voice channel playback.

### External Services
- **Discord API**: Core platform for bot operation.
- **PostgreSQL**: Primary data storage.
- **YouTube Data API**: Used for polling YouTube channel updates for notifications.
- **ChatGPT**: Integrated for dynamic responses in troll mode.

### Bot Intents
- `members`, `messages`, `message_content`, `guilds`.