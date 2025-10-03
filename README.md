# Discord Moderation Bot - Excalium

A comprehensive Discord bot featuring member welcome messages, auto-moderation with censorship and spam detection, XP/leveling system, scheduled messaging, and AI-powered commands. Built with a configurable, permission-based system where administrators and designated staff roles can control all bot behaviors.

## Features

### Phase 1 (Current)
- **Auto-Moderation**
  - Censored word filtering with configurable auto-delete
  - Spam detection with sliding time windows
  - Automatic muting with scheduled unmuting
  - Configurable thresholds and time windows
  - Action logging to database
  
- **Permission System**
  - Staff = guild administrators OR designated staff roles
  - Granular control over bot configuration
  
- **Database-Backed Configuration**
  - All settings persist across bot restarts
  - PostgreSQL backend with asyncpg
  - Migration system for schema updates

## Requirements

- Python 3.8+
- PostgreSQL database
- Discord Bot Token
- Replit account (or any hosting platform)

## Installation on Replit

### 1. Set Environment Secrets

Click on "Secrets" (lock icon) in the left sidebar and add the following:

- `DISCORD_BOT_TOKEN`: Your Discord bot token from [Discord Developer Portal](https://discord.com/developers/applications)
- `DATABASE_URL`: Your PostgreSQL connection string (automatically provided by Replit)
- `RUN_KEEPALIVE` (optional): Set to `true` to enable keep-alive endpoint on port 8080

### 2. Install Dependencies

Dependencies are automatically installed from `requirements.txt`:

```bash
discord.py>=2.0.0
asyncpg>=0.29.0
apscheduler>=3.10.0
aiohttp>=3.9.0
python-dotenv>=1.0.0
pytest>=7.0.0
```

### 3. Run Database Migration

Apply the initial database schema:

```bash
bash tools/run_migrations.sh
```

Or manually with psql:

```bash
psql "$DATABASE_URL" -f db/migrations/0001_init.sql
```

### 4. Start the Bot

Click the "Run" button in Replit, or use:

```bash
python main.py
```

## Project Structure

```
.
├── main.py                      # Bot entry point, cog loader, keep-alive server
├── config.py                    # Central configuration and constants
├── requirements.txt             # Python dependencies
├── README.md                    # This file
├── cogs/
│   ├── __init__.py
│   └── moderation.py            # Moderation features and commands
├── db/
│   └── migrations/
│       └── 0001_init.sql        # Initial database schema
├── utils/
│   └── rate_limiter.py          # API retry logic with exponential backoff
├── tests/
│   └── unit_test_core.py        # Unit tests for moderation logic
└── tools/
    └── run_migrations.sh        # Migration runner script
```

## Database Schema

### Tables

- **guild_config**: Guild-specific configuration (mute settings, thresholds, etc.)
- **staff_roles**: Roles that have staff permissions
- **welcome_roles**: Roles to assign to new members
- **censor_words**: Words to censor per guild
- **action_logs**: Audit log of all moderation actions

## Configuration

### Default Values

- **Censor Window**: 3 minutes
- **Censor Threshold**: 3 violations
- **Mute Duration**: 15 minutes
- **Spam Threshold**: 30 messages per minute
- **Auto-Mute**: Enabled by default
- **Auto-Delete Censored**: Disabled by default

### Moderation Commands

All commands require staff permissions (administrator or designated staff role).

#### Censored Words Management

```
!addcensorword <word>           - Add a word to the censor list
!removecensorword <word>        - Remove a word from the censor list
!censorwords                    - List all censored words
```

#### Configuration Commands

```
!setmuteduration <minutes>      - Set default mute duration
!spammuteconfig <count> <mins>  - Configure spam threshold (e.g., 30 messages in 1 minute)
!censormuteconfig <count> <mins> - Configure censor threshold (e.g., 3 violations in 3 minutes)
!mutemessage <template>         - Set mute message template (use {duration} for minutes)
!setleavechannel <channel_id>   - Set channel for leave messages
```

#### Toggle Commands

```
!enableautomute                 - Enable automatic muting for violations
!disableautomute                - Disable automatic muting
!enableautocensor               - Enable auto-delete of censored messages
!disableautocensor              - Disable auto-delete of censored messages
```

## Usage Examples

### Setting Up Moderation

1. **Add censored words:**
   ```
   !addcensorword badword
   !addcensorword spam
   ```

2. **Configure spam detection:**
   ```
   !spammuteconfig 30 1
   ```
   This will mute users who send 30+ messages in 1 minute.

3. **Configure censor violations:**
   ```
   !censormuteconfig 3 3
   ```
   This will mute users who use censored words 3 times in 3 minutes.

4. **Set mute duration:**
   ```
   !setmuteduration 30
   ```
   Users will be muted for 30 minutes.

5. **Enable auto-delete:**
   ```
   !enableautocensor
   ```
   Messages containing censored words will be automatically deleted.

6. **Customize mute message:**
   ```
   !mutemessage You have been temporarily muted for {duration} minutes. Please review our server rules.
   ```

### Testing Moderation Flow

To test auto-mute functionality:

1. Add a test word to censor: `!addcensorword testword`
2. Set a low threshold: `!censormuteconfig 2 5`
3. Send 2 messages containing "testword" within 5 minutes
4. The bot will automatically mute you for the configured duration

## Running Tests

Run the unit test suite:

```bash
pytest tests/unit_test_core.py -v
```

Or run all tests:

```bash
pytest -v
```

Tests cover:
- Censor violation tracking with sliding windows
- Spam detection logic
- Mute/unmute scheduling behavior
- Permission validation

## Error Handling

The bot implements robust error handling:

- **Rate Limiting (429)**: Exponential backoff with configurable retries
- **Database Errors**: Graceful degradation, operations continue when possible
- **API Errors**: Logged with context, never expose sensitive information
- **Permission Errors**: Clear user-facing error messages

## Keep-Alive Feature

If `RUN_KEEPALIVE=true`, the bot starts an HTTP server on port 8080 that responds to `GET /` with "Bot is running". This is useful for:

- Health checks from monitoring services
- Keeping the bot alive on free hosting platforms
- Integration with uptime monitoring tools

## Logging

Logs are written to stdout with timestamps and severity levels:

```
2025-01-03 10:30:45 INFO discord.client Logging in using static token
2025-01-03 10:30:46 INFO __main__ ExcaliumBot#1234 has connected to Discord!
2025-01-03 10:30:46 INFO __main__ Database connection pool created
2025-01-03 10:30:46 INFO __main__ Loaded cog: cogs.moderation
```

## Database Management

### Applying Migrations

Always use the migration script or psql to apply schema changes:

```bash
bash tools/run_migrations.sh
```

### Viewing Action Logs

Connect to the database and query:

```sql
SELECT * FROM action_logs 
WHERE guild_id = YOUR_GUILD_ID 
ORDER BY created_at DESC 
LIMIT 10;
```

### Checking Guild Configuration

```sql
SELECT * FROM guild_config WHERE guild_id = YOUR_GUILD_ID;
```

## Troubleshooting

### Bot doesn't respond to commands

1. Check that the bot is online in your Discord server
2. Verify you have staff permissions (administrator or staff role)
3. Check the command prefix is `!`
4. Review logs for error messages

### Database connection errors

1. Verify `DATABASE_URL` is set correctly in secrets
2. Check the database is running and accessible
3. Ensure migrations have been applied

### Mute not working

1. Verify the bot has "Manage Roles" permission
2. Ensure the bot's role is higher than the "Muted" role
3. Check that `!enableautomute` has been run

### Messages not being deleted

1. Ensure the bot has "Manage Messages" permission
2. Verify `!enableautocensor` has been run
3. Check that words are in the censor list with `!censorwords`

## Development

### Adding New Cogs

1. Create a new file in `cogs/` directory
2. Define your cog class extending `commands.Cog`
3. Add `async def setup(bot)` function
4. Register in `main.py` cog loader

### Running in Development

Set environment variables in a `.env` file:

```
DISCORD_BOT_TOKEN=your_token_here
DATABASE_URL=postgresql://user:pass@localhost/dbname
RUN_KEEPALIVE=false
```

Then run:

```bash
python main.py
```

## Security Notes

- Never commit your `.env` file or expose `DISCORD_BOT_TOKEN`
- Database credentials are managed through environment variables
- All database queries use parameterized statements to prevent SQL injection
- Secrets are never logged in plain text

## License

MIT License - See LICENSE file for details

## Support

For issues or questions:
1. Check the logs for error messages
2. Review the troubleshooting section
3. Verify all environment variables are set correctly
4. Ensure database migrations have been applied

## Future Phases

- **Phase 2**: XP/Leveling system with role rewards
- **Phase 3**: Scheduled messaging and announcements
- **Phase 4**: AI-powered commands and responses
- **Phase 5**: Advanced analytics and reporting
