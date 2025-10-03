# Discord Moderation Bot - Excalium

## Overview

A comprehensive Discord bot for the "Excalium" server featuring member welcome messages with role assignment, auto-moderation (censorship, spam detection, auto-muting), XP/leveling system, scheduled messaging, and AI-powered commands. The bot uses a configurable, permission-based system where administrators and designated staff roles can control all bot behaviors through Discord commands.

**Current Status:** Phase 2 complete - Leveling system, invite tracking, scheduled boosters, and admin export tools implemented and tested.

## User Preferences

Preferred communication style: Simple, everyday language.

## Recent Changes (Last Updated: October 3, 2025)

### Phase 2 Implementation (Latest)
- ✅ Implemented XP/Leveling system with message, reaction, and event XP
- ✅ Added booster role multipliers and scheduled XP boosters
- ✅ Implemented level role rewards system
- ✅ Created invite tracking with attribution and leaderboards
- ✅ Added admin configuration export tool
- ✅ Comprehensive test suite for Phase 2 (15 tests, all passing)
- ✅ Database migration 0002_leveling_invites.sql applied

### Phase 1 Implementation
- ✅ Restructured project with cog-based architecture
- ✅ Implemented comprehensive moderation system
- ✅ Added database migration framework
- ✅ Created unit testing suite (13 tests, all passing)
- ✅ Implemented API retry logic with exponential backoff
- ✅ Added optional keep-alive HTTP endpoint
- ✅ Added staff management (!setstaffrole, !setwelcomechannel, !setjoinrole)

## Project Architecture

### Bot Framework
- **Technology**: discord.py v2.x with cogs extension
- **Design Pattern**: Modular cog-based architecture for feature separation
- **Database**: PostgreSQL with asyncpg for async operations
- **Scheduler**: APScheduler for delayed/scheduled tasks
- **Testing**: pytest with pytest-asyncio for comprehensive coverage

### Project Structure
```
.
├── main.py                         # Entry point, cog loader, keep-alive server
├── config.py                       # Central configuration and db_pool accessor
├── requirements.txt                # Dependencies with minimum versions
├── cogs/
│   ├── moderation.py              # Moderation features and commands
│   ├── leveling.py                # XP/leveling system (Phase 2)
│   ├── invites.py                 # Invite tracking (Phase 2)
│   └── admin.py                   # Admin tools and config export (Phase 2)
├── db/
│   └── migrations/
│       ├── 0001_init.sql          # Initial schema migration
│       └── 0002_leveling_invites.sql  # Phase 2 leveling and invites
├── utils/
│   └── rate_limiter.py            # API retry logic with exponential backoff
├── tests/
│   ├── unit_test_core.py          # Phase 1 unit tests (13 tests)
│   └── test_leveling_invites.py   # Phase 2 unit tests (15 tests)
└── tools/
    └── run_migrations.sh          # Database migration runner
```

### Database Schema

#### Phase 1 Tables
1. **guild_config**: Guild-specific configuration
   - Welcome settings, mute configuration, thresholds, message templates
   - Leveling settings: XP ranges, cooldowns, scaling multipliers
   - Default values: 15min mute, 3 censor violations in 3 minutes, 30 spam messages in 1 minute
   - XP defaults: 25-50 message XP, 60s cooldown, 1.0 scaling multiplier

2. **staff_roles**: Roles with staff permissions
   - Allows non-admins to have moderation powers

3. **welcome_roles**: Roles assigned to new members
   - Configurable per guild

4. **censor_words**: Censored word list per guild
   - Supports auto-delete and violation tracking

5. **action_logs**: Audit trail of all moderation actions
   - Records mutes, unmutes, censorship events, etc.

#### Phase 2 Tables
6. **user_xp**: User XP and level tracking
   - Stores XP, level, and last XP timestamp per user per guild
   - Indexed for efficient leaderboard queries

7. **xp_booster_roles**: Role-based XP multipliers
   - Configurable multipliers per role (or exclusion roles with 0x)
   - Highest multiplier applies if user has multiple booster roles

8. **scheduled_boosters**: Time-based global XP multipliers
   - Start/end timestamps for temporary XP events
   - Multiple scheduled boosters can be active simultaneously

9. **invite_tracking**: Invite usage attribution
   - Tracks which inviter recruited each member
   - Successful joins and total uses per invite code

10. **level_roles**: Level-based role rewards
    - Auto-assign roles when users reach specific levels
    - Multiple roles can be configured at different thresholds

### Authentication & Authorization

#### Permission Model
- **Staff**: Guild administrators OR members with roles in `staff_roles` table
- **Token Management**: Environment variable-based (`DISCORD_BOT_TOKEN`)
- **Database Credentials**: Via `DATABASE_URL` environment variable
- **Optional Keep-Alive**: `RUN_KEEPALIVE=true` enables HTTP endpoint on port 8080

### Moderation System

#### Features
1. **Censored Word Filtering**
   - Per-guild word list
   - Optional auto-delete of messages
   - Sliding window violation tracking (default: 3 violations in 3 minutes)

2. **Spam Detection**
   - Message count tracking per user
   - Sliding window analysis (default: 30 messages in 1 minute)
   - Automatic muting on threshold breach

3. **Auto-Muting**
   - Configurable mute duration (default: 15 minutes)
   - Automatic role creation with channel permission overrides
   - Scheduled unmuting via APScheduler
   - Custom mute message templates

4. **Action Logging**
   - All moderation actions logged to database
   - Includes metadata (reason, moderator, timestamp)
   - Queryable audit trail

#### Available Commands

**Moderation Commands (Staff Only)**
- `!addcensorword <word>` - Add censored word
- `!removecensorword <word>` - Remove censored word
- `!censorwords` - List all censored words
- `!setmuteduration <minutes>` - Set default mute duration
- `!spammuteconfig <count> <minutes>` - Configure spam threshold
- `!censormuteconfig <count> <minutes>` - Configure censor threshold
- `!enableautomute` / `!disableautomute` - Toggle auto-muting
- `!enableautocensor` / `!disableautocensor` - Toggle auto-delete
- `!mutemessage <template>` - Set mute DM template (use {duration})
- `!setleavechannel <channel_id>` - Set leave message channel
- `!setstaffrole <role name>` - Assign a role with staff permissions
- `!setwelcomechannel <channel_id>` - Set welcome message channel
- `!setjoinrole <role name>` - Set role to auto-assign to new members

**Leveling Commands (Staff Only)**
- `!messagexprange <min> <max>` - Set XP range for messages
- `!messagexpcooldown <seconds>` - Set XP cooldown duration
- `!levelscaling <multiplier>` - Set level scaling multiplier
- `!eventxp <min> <max>` - Set XP range for events
- `!reactionxp <min> <max>` - Set XP range for reactions
- `!boosterrole <role> <multiplier>` - Add XP multiplier role (use 0 for exclusion)
- `!boosterroles` - List all booster roles
- `!boosterroleremove <role>` - Remove a booster role
- `!scheduledbooster <name> <start_iso> <end_iso> <multiplier>` - Add scheduled XP booster
- `!scheduledboosterremove <name>` - Remove scheduled booster
- `!levelrole <role> <level>` - Assign role reward at specific level
- `!enableleveling` / `!disableleveling` - Toggle leveling system

**Leveling Commands (Members)**
- `!levelcheck [user]` - Check your level or another user's level
- `!levelleaderboard` - Show top 10 users by XP

**Invite Tracking Commands (Staff Only)**
- `!enabletracking` / `!disabletracking` - Toggle invite tracking
- `!inviteleaderboard` - Show top inviters for the server

**Admin Commands (Administrator Only)**
- `!exportconfig` - Export server configuration as JSON

### Error Handling

#### Rate Limiting
- Exponential backoff for Discord API 429 errors
- Configurable retry attempts (default: 5)
- Max delay cap to prevent excessive waits

#### Database Errors
- Graceful degradation when DB unavailable
- Connection pooling (2-10 connections)
- Parameterized queries to prevent SQL injection

#### Discord API Errors
- Safe wrappers for common operations (send, add_roles, remove_roles)
- Permission error handling with user-friendly messages
- Never log secrets or tokens

### Testing

#### Unit Test Coverage

**Phase 1 Tests (13 tests)**
- ✅ Censor violation tracking with sliding windows
- ✅ Spam detection logic
- ✅ Mute/unmute scheduling
- ✅ Staff permission validation
- ✅ Multi-user and multi-guild isolation

**Phase 2 Tests (15 tests)**
- ✅ Level calculation from XP
- ✅ XP requirement calculations
- ✅ Level scaling with multipliers
- ✅ XP multiplier logic (boosters, scheduled events)
- ✅ XP cooldown enforcement
- ✅ Invite tracking and attribution
- ✅ Level progression sequences

**Status**: 28/28 tests passing

#### Test Execution
```bash
# Run all tests
pytest tests/ -v

# Run Phase 1 tests only
pytest tests/unit_test_core.py -v

# Run Phase 2 tests only
pytest tests/test_leveling_invites.py -v
```

### Configuration Defaults

- **Censor Window**: 3 minutes
- **Censor Threshold**: 3 violations
- **Mute Duration**: 15 minutes
- **Spam Threshold**: 30 messages
- **Spam Window**: 1 minute
- **Auto-Mute**: Enabled
- **Auto-Delete Censored**: Disabled
- **Command Prefix**: `!`

## External Dependencies

### Python Packages
- **discord.py** (>=2.0.0): Discord API wrapper
- **asyncpg** (>=0.29.0): Async PostgreSQL driver
- **apscheduler** (>=3.10.0): Task scheduling
- **aiohttp** (>=3.9.0): Async HTTP client/server
- **python-dotenv** (>=1.0.0): Environment variable loading
- **pytest** (>=7.0.0): Testing framework
- **pytest-asyncio** (>=0.21.0): Async test support

### External Services
- **Discord API**: Bot gateway and REST endpoints
- **PostgreSQL**: Database backend (provided by Replit)

### Bot Intents (Required)
- `members`: Track member join/leave events
- `messages`: Read message content
- `message_content`: Access message text
- `guilds`: Server information

## Deployment

### Environment Variables
Required:
- `DISCORD_BOT_TOKEN`: Bot token from Discord Developer Portal
- `DATABASE_URL`: PostgreSQL connection string (auto-provided on Replit)

Optional:
- `RUN_KEEPALIVE`: Set to `true` to enable keep-alive endpoint on port 8080

### Migration
Apply database schema before first run:
```bash
bash tools/run_migrations.sh
```

Or manually:
```bash
# Apply Phase 1 migration
psql "$DATABASE_URL" -f db/migrations/0001_init.sql

# Apply Phase 2 migration
psql "$DATABASE_URL" -f db/migrations/0002_leveling_invites.sql
```

### Running the Bot
Click "Run" in Replit or execute:
```bash
python main.py
```

## Future Phases

- ~~**Phase 2**: XP/Leveling system with role rewards~~ ✅ Complete
- **Phase 3**: Scheduled messaging and announcements
- **Phase 4**: AI-powered commands and responses
- **Phase 5**: Advanced analytics and reporting

## Design Notes

- **Nintendo-style aesthetic**: To be implemented in future UI/UX features
- **Multiplayer features**: Consideration for future game integration commands
- **Scalability**: Cog architecture allows easy feature additions
- **Maintainability**: Comprehensive testing ensures reliability across updates
