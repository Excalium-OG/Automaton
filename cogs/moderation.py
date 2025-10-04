"""
Moderation cog for the Discord bot.
Handles censorship, spam detection, auto-muting, and moderation commands.
"""
import logging
from datetime import datetime, timedelta
from collections import defaultdict
from typing import Dict, List, Tuple
import discord
from discord.ext import commands
from apscheduler.schedulers.asyncio import AsyncIOScheduler
import config
from utils.rate_limiter import safe_send, safe_add_roles, safe_remove_roles

logger = logging.getLogger(__name__)


class Moderation(commands.Cog):
    """Moderation features including censorship, spam detection, and auto-muting."""
    
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.scheduler = AsyncIOScheduler()
        self.scheduler.start()
        
        # In-memory counters: guild_id -> user_id -> [(timestamp, message_type)]
        self.user_violations: Dict[int, Dict[int, List[Tuple[datetime, str]]]] = defaultdict(lambda: defaultdict(list))
        
        # In-memory spam counters: guild_id -> user_id -> [timestamps]
        self.spam_counters: Dict[int, Dict[int, List[datetime]]] = defaultdict(lambda: defaultdict(list))
    
    async def is_staff(self, ctx: commands.Context) -> bool:
        """
        Check if the command author is a staff member.
        Staff = guild administrators OR members with roles in staff_roles table.
        
        Args:
            ctx: The command context.
            
        Returns:
            True if the user is staff, False otherwise.
        """
        if ctx.author.guild_permissions.administrator:
            return True
        
        pool = config.get_db_pool()
        if not pool:
            return False
        
        async with pool.acquire() as conn:
            staff_roles = await conn.fetch(
                "SELECT role_id FROM staff_roles WHERE guild_id = $1",
                ctx.guild.id
            )
        
        staff_role_ids = {row['role_id'] for row in staff_roles}
        return any(role.id in staff_role_ids for role in ctx.author.roles)
    
    async def ensure_guild_config(self, guild_id: int) -> None:
        """
        Ensure a guild has a configuration entry.
        
        Args:
            guild_id: The Discord guild ID.
        """
        pool = config.get_db_pool()
        if not pool:
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO guild_config (guild_id, auto_mute_enabled, auto_delete_censored, 
                                         mute_duration_minutes, censor_threshold, censor_window_minutes,
                                         spam_threshold, spam_window_minutes, mute_message_template)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                ON CONFLICT (guild_id) DO NOTHING
                """,
                guild_id, config.DEFAULT_AUTO_MUTE_ENABLED, config.DEFAULT_AUTO_DELETE_CENSORED,
                config.DEFAULT_MUTE_DURATION_MINUTES, config.DEFAULT_CENSOR_THRESHOLD,
                config.DEFAULT_CENSOR_WINDOW_MINUTES, config.DEFAULT_SPAM_THRESHOLD,
                config.DEFAULT_SPAM_WINDOW_MINUTES, config.DEFAULT_MUTE_MESSAGE
            )
    
    async def get_guild_config(self, guild_id: int) -> dict:
        """
        Get the guild's moderation configuration.
        
        Args:
            guild_id: The Discord guild ID.
            
        Returns:
            Dictionary with guild configuration.
        """
        await self.ensure_guild_config(guild_id)
        pool = config.get_db_pool()
        if not pool:
            return {}
        
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM guild_config WHERE guild_id = $1",
                guild_id
            )
        
        return dict(row) if row else {}
    
    async def log_action(self, guild_id: int, user_id: int, action_type: str, 
                        reason: str = None, moderator_id: int = None, metadata: dict = None) -> None:
        """
        Log a moderation action to the database.
        
        Args:
            guild_id: The Discord guild ID.
            user_id: The user being acted upon.
            action_type: Type of action (mute, unmute, censor, etc.).
            reason: Reason for the action.
            moderator_id: ID of the moderator who took the action.
            metadata: Additional metadata as a dictionary.
        """
        pool = config.get_db_pool()
        if not pool:
            return
        
        import json
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO action_logs (guild_id, user_id, action_type, reason, moderator_id, metadata)
                VALUES ($1, $2, $3, $4, $5, $6)
                """,
                guild_id, user_id, action_type, reason, moderator_id,
                json.dumps(metadata) if metadata else None
            )
    
    async def get_or_create_muted_role(self, guild: discord.Guild) -> discord.Role:
        """
        Get or create a "Muted" role with appropriate permissions.
        
        Args:
            guild: The Discord guild.
            
        Returns:
            The muted role.
        """
        muted_role = discord.utils.get(guild.roles, name="Muted")
        
        if not muted_role:
            muted_role = await guild.create_role(
                name="Muted",
                reason="Auto-created for moderation"
            )
            
            # Update channel permissions to deny sending messages
            for channel in guild.channels:
                if isinstance(channel, (discord.TextChannel, discord.VoiceChannel)):
                    try:
                        await channel.set_permissions(
                            muted_role,
                            send_messages=False,
                            speak=False,
                            add_reactions=False
                        )
                    except discord.Forbidden:
                        logger.warning(f"Could not set permissions for {channel.name}")
        
        return muted_role
    
    async def mute_user(self, guild: discord.Guild, user: discord.Member, 
                       duration_minutes: int, reason: str) -> None:
        """
        Mute a user and schedule automatic unmute.
        
        Args:
            guild: The Discord guild.
            user: The member to mute.
            duration_minutes: Duration of the mute in minutes.
            reason: Reason for the mute.
        """
        muted_role = await self.get_or_create_muted_role(guild)
        
        try:
            await safe_add_roles(user, muted_role)
            
            # Get mute message template
            guild_config = await self.get_guild_config(guild.id)
            message_template = guild_config.get('mute_message_template', config.DEFAULT_MUTE_MESSAGE)
            
            # Send DM to user
            try:
                await user.send(message_template.format(duration=duration_minutes))
            except discord.Forbidden:
                logger.info(f"Could not DM user {user.id}")
            
            # Log the action
            await self.log_action(
                guild.id, user.id, 'mute', reason,
                metadata={'duration_minutes': duration_minutes}
            )
            
            # Schedule unmute
            unmute_time = datetime.now() + timedelta(minutes=duration_minutes)
            self.scheduler.add_job(
                self.unmute_user,
                'date',
                run_date=unmute_time,
                args=[guild.id, user.id]
            )
            
            logger.info(f"Muted user {user.id} in guild {guild.id} for {duration_minutes} minutes")
            
        except discord.Forbidden:
            logger.error(f"Failed to mute user {user.id}: Missing permissions")
    
    async def unmute_user(self, guild_id: int, user_id: int) -> None:
        """
        Unmute a user by removing the Muted role.
        
        Args:
            guild_id: The Discord guild ID.
            user_id: The user ID to unmute.
        """
        guild = self.bot.get_guild(guild_id)
        if not guild:
            return
        
        member = guild.get_member(user_id)
        if not member:
            return
        
        muted_role = discord.utils.get(guild.roles, name="Muted")
        if muted_role and muted_role in member.roles:
            try:
                await safe_remove_roles(member, muted_role)
                await self.log_action(guild_id, user_id, 'unmute', 'Automatic unmute')
                logger.info(f"Unmuted user {user_id} in guild {guild_id}")
            except discord.Forbidden:
                logger.error(f"Failed to unmute user {user_id}: Missing permissions")
    
    def check_spam(self, guild_id: int, user_id: int, threshold: int, window_minutes: int) -> bool:
        """
        Check if a user has exceeded the spam threshold.
        
        Args:
            guild_id: The Discord guild ID.
            user_id: The user ID to check.
            threshold: Number of messages that triggers spam.
            window_minutes: Time window for counting messages.
            
        Returns:
            True if spam threshold exceeded, False otherwise.
        """
        now = datetime.now()
        cutoff = now - timedelta(minutes=window_minutes)
        
        # Clean old entries
        self.spam_counters[guild_id][user_id] = [
            ts for ts in self.spam_counters[guild_id][user_id] if ts > cutoff
        ]
        
        # Add current message
        self.spam_counters[guild_id][user_id].append(now)
        
        return len(self.spam_counters[guild_id][user_id]) >= threshold
    
    def check_censor_violations(self, guild_id: int, user_id: int, threshold: int, window_minutes: int) -> bool:
        """
        Check if a user has exceeded the censor violation threshold.
        
        Args:
            guild_id: The Discord guild ID.
            user_id: The user ID to check.
            threshold: Number of violations that triggers action.
            window_minutes: Time window for counting violations.
            
        Returns:
            True if threshold exceeded, False otherwise.
        """
        now = datetime.now()
        cutoff = now - timedelta(minutes=window_minutes)
        
        # Clean old entries
        self.user_violations[guild_id][user_id] = [
            (ts, vtype) for ts, vtype in self.user_violations[guild_id][user_id] if ts > cutoff
        ]
        
        # Add current violation
        self.user_violations[guild_id][user_id].append((now, 'censor'))
        
        # Count censor violations only
        censor_count = sum(1 for _, vtype in self.user_violations[guild_id][user_id] if vtype == 'censor')
        
        return censor_count >= threshold
    
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """Handle message events for moderation."""
        if message.author.bot or not message.guild:
            return
        
        guild_id = message.guild.id
        user_id = message.author.id
        
        # Get guild config
        guild_config = await self.get_guild_config(guild_id)
        if not guild_config:
            return
        
        pool = config.get_db_pool()
        if not pool:
            return
        
        # Check for censored words
        async with pool.acquire() as conn:
            censor_words = await conn.fetch(
                "SELECT word FROM censor_words WHERE guild_id = $1",
                guild_id
            )
        
        censored_words_list = [row['word'].lower() for row in censor_words]
        message_lower = message.content.lower()
        
        contains_censored = any(word in message_lower for word in censored_words_list)
        
        if contains_censored:
            # Delete message if auto-delete is enabled
            if guild_config.get('auto_delete_censored', False):
                try:
                    await message.delete()
                except discord.Forbidden:
                    logger.warning(f"Could not delete message {message.id}")
            
            # Check if threshold is exceeded
            if guild_config.get('auto_mute_enabled', True):
                threshold = guild_config.get('censor_threshold', config.DEFAULT_CENSOR_THRESHOLD)
                window = guild_config.get('censor_window_minutes', config.DEFAULT_CENSOR_WINDOW_MINUTES)
                
                if self.check_censor_violations(guild_id, user_id, threshold, window):
                    duration = guild_config.get('mute_duration_minutes', config.DEFAULT_MUTE_DURATION_MINUTES)
                    await self.mute_user(
                        message.guild,
                        message.author,
                        duration,
                        f"Exceeded censor threshold ({threshold} violations in {window} minutes)"
                    )
                    # Clear violations after mute
                    self.user_violations[guild_id][user_id] = []
        
        # Check for spam
        if guild_config.get('auto_mute_enabled', True):
            spam_threshold = guild_config.get('spam_threshold', config.DEFAULT_SPAM_THRESHOLD)
            spam_window = guild_config.get('spam_window_minutes', config.DEFAULT_SPAM_WINDOW_MINUTES)
            
            if self.check_spam(guild_id, user_id, spam_threshold, spam_window):
                duration = guild_config.get('mute_duration_minutes', config.DEFAULT_MUTE_DURATION_MINUTES)
                await self.mute_user(
                    message.guild,
                    message.author,
                    duration,
                    f"Spam detected ({spam_threshold} messages in {spam_window} minute(s))"
                )
                # Clear spam counter after mute
                self.spam_counters[guild_id][user_id] = []
    
    @commands.command(name='addcensorword')
    async def add_censor_word(self, ctx: commands.Context, *, word: str):
        """Add a word to the censor list (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO censor_words (guild_id, word) VALUES ($1, $2)",
                    ctx.guild.id, word.lower()
                )
            await ctx.send(f"✅ Added '{word}' to the censor list.")
            await self.log_action(ctx.guild.id, ctx.author.id, 'add_censor_word', 
                                 metadata={'word': word}, moderator_id=ctx.author.id)
        except Exception as e:
            if 'unique' in str(e).lower():
                await ctx.send(f"❌ '{word}' is already in the censor list.")
            else:
                logger.error(f"Error adding censor word: {e}")
                await ctx.send("❌ Failed to add word to censor list.")
    
    @commands.command(name='removecensorword')
    async def remove_censor_word(self, ctx: commands.Context, *, word: str):
        """Remove a word from the censor list (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            result = await conn.execute(
                "DELETE FROM censor_words WHERE guild_id = $1 AND word = $2",
                ctx.guild.id, word.lower()
            )
        
        if result == "DELETE 0":
            await ctx.send(f"❌ '{word}' was not in the censor list.")
        else:
            await ctx.send(f"✅ Removed '{word}' from the censor list.")
            await self.log_action(ctx.guild.id, ctx.author.id, 'remove_censor_word',
                                 metadata={'word': word}, moderator_id=ctx.author.id)
    
    @commands.command(name='censorwords')
    async def list_censor_words(self, ctx: commands.Context):
        """List all censored words (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            words = await conn.fetch(
                "SELECT word FROM censor_words WHERE guild_id = $1 ORDER BY word",
                ctx.guild.id
            )
        
        if not words:
            await ctx.send("📝 No censored words configured.")
            return
        
        word_list = ', '.join([f"`{row['word']}`" for row in words])
        await ctx.send(f"📝 **Censored words:** {word_list}")
    
    @commands.command(name='setmuteduration')
    async def set_mute_duration(self, ctx: commands.Context, minutes: int):
        """Set the default mute duration in minutes (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        if minutes < 1:
            await ctx.send("❌ Mute duration must be at least 1 minute.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET mute_duration_minutes = $1 WHERE guild_id = $2",
                minutes, ctx.guild.id
            )
        
        await ctx.send(f"✅ Mute duration set to {minutes} minutes.")
    
    @commands.command(name='spammuteconfig')
    async def spam_mute_config(self, ctx: commands.Context, count: int, minutes: int):
        """Configure spam detection threshold (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                """UPDATE guild_config SET spam_threshold = $1, spam_window_minutes = $2 
                   WHERE guild_id = $3""",
                count, minutes, ctx.guild.id
            )
        
        await ctx.send(f"✅ Spam detection set to {count} messages in {minutes} minute(s).")
    
    @commands.command(name='censormuteconfig')
    async def censor_mute_config(self, ctx: commands.Context, count: int, minutes: int):
        """Configure censor violation threshold (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                """UPDATE guild_config SET censor_threshold = $1, censor_window_minutes = $2 
                   WHERE guild_id = $3""",
                count, minutes, ctx.guild.id
            )
        
        await ctx.send(f"✅ Censor threshold set to {count} violations in {minutes} minute(s).")
    
    @commands.command(name='enableautomute')
    async def enable_auto_mute(self, ctx: commands.Context):
        """Enable automatic muting (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET auto_mute_enabled = TRUE WHERE guild_id = $1",
                ctx.guild.id
            )
        
        await ctx.send("✅ Automatic muting has been enabled.")
    
    @commands.command(name='disableautomute')
    async def disable_auto_mute(self, ctx: commands.Context):
        """Disable automatic muting (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET auto_mute_enabled = FALSE WHERE guild_id = $1",
                ctx.guild.id
            )
        
        await ctx.send("✅ Automatic muting has been disabled.")
    
    @commands.command(name='enableautocensor')
    async def enable_auto_censor(self, ctx: commands.Context):
        """Enable automatic deletion of censored messages (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET auto_delete_censored = TRUE WHERE guild_id = $1",
                ctx.guild.id
            )
        
        await ctx.send("✅ Automatic deletion of censored messages has been enabled.")
    
    @commands.command(name='disableautocensor')
    async def disable_auto_censor(self, ctx: commands.Context):
        """Disable automatic deletion of censored messages (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET auto_delete_censored = FALSE WHERE guild_id = $1",
                ctx.guild.id
            )
        
        await ctx.send("✅ Automatic deletion of censored messages has been disabled.")
    
    @commands.command(name='mutemessage')
    async def set_mute_message(self, ctx: commands.Context, *, template: str):
        """Set the mute message template (staff only). Use {duration} for minutes."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET mute_message_template = $1 WHERE guild_id = $2",
                template, ctx.guild.id
            )
        
        await ctx.send(f"✅ Mute message template updated.")
    
    @commands.command(name='setleavechannel')
    async def set_leave_channel(self, ctx: commands.Context, channel_id: str):
        """Set the channel for leave messages (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        try:
            channel_id_int = int(channel_id)
        except ValueError:
            await ctx.send("❌ Invalid channel ID.")
            return
        
        channel = ctx.guild.get_channel(channel_id_int)
        if not channel:
            await ctx.send(f"❌ Channel with ID {channel_id} not found.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET leave_channel_id = $1 WHERE guild_id = $2",
                channel_id_int, ctx.guild.id
            )
        
        await ctx.send(f"✅ Leave messages will be sent to {channel.mention}.")
    
    @commands.command(name='setstaffrole')
    async def set_staff_role(self, ctx: commands.Context, *, role_name: str):
        """Assign a role with staff permissions (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        # Find the role by name (case-insensitive)
        role = discord.utils.find(lambda r: r.name.lower() == role_name.lower(), ctx.guild.roles)
        if not role:
            await ctx.send(f"❌ Role '{role_name}' not found in this server.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO staff_roles (guild_id, role_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                    ctx.guild.id, role.id
                )
            await ctx.send(f"✅ Role '{role.name}' has been added as a staff role.")
            await self.log_action(ctx.guild.id, ctx.author.id, 'add_staff_role',
                                 metadata={'role_id': role.id, 'role_name': role.name}, 
                                 moderator_id=ctx.author.id)
        except Exception as e:
            logger.error(f"Error adding staff role: {e}")
            await ctx.send("❌ Failed to add staff role.")
    
    @commands.command(name='setwelcomechannel')
    async def set_welcome_channel(self, ctx: commands.Context, channel_id: str):
        """Set the channel for welcome messages (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        try:
            channel_id_int = int(channel_id)
        except ValueError:
            await ctx.send("❌ Invalid channel ID.")
            return
        
        channel = ctx.guild.get_channel(channel_id_int)
        if not channel:
            await ctx.send(f"❌ Channel with ID {channel_id} not found.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET welcome_channel_id = $1, welcome_message_enabled = TRUE WHERE guild_id = $2",
                channel_id_int, ctx.guild.id
            )
        
        await ctx.send(f"✅ Welcome messages will be sent to {channel.mention}.")
    
    @commands.command(name='setwelcomemessage')
    async def set_welcome_message(self, ctx: commands.Context, *, message: str):
        """Set custom welcome message (staff only). Use {server_name}, {user_mention}, {user_name} as placeholders."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET welcome_message_text = $1 WHERE guild_id = $2",
                message, ctx.guild.id
            )
        
        await ctx.send(f"✅ Welcome message updated!\nPreview: {message.format(server_name=ctx.guild.name, user_mention=ctx.author.mention, user_name=ctx.author.name)}")
    
    @commands.command(name='setleavechannel')
    async def set_leave_channel(self, ctx: commands.Context, channel_id: str):
        """Set the channel for leave messages (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        try:
            channel_id_int = int(channel_id)
        except ValueError:
            await ctx.send("❌ Invalid channel ID.")
            return
        
        channel = ctx.guild.get_channel(channel_id_int)
        if not channel:
            await ctx.send(f"❌ Channel with ID {channel_id} not found.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET leave_channel_id = $1, leave_message_enabled = TRUE WHERE guild_id = $2",
                channel_id_int, ctx.guild.id
            )
        
        await ctx.send(f"✅ Leave messages will be sent to {channel.mention}.")
    
    @commands.command(name='setleavemessage')
    async def set_leave_message(self, ctx: commands.Context, *, message: str):
        """Set custom leave message (staff only). Use {server_name}, {user_mention}, {user_name} as placeholders."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET leave_message_text = $1 WHERE guild_id = $2",
                message, ctx.guild.id
            )
        
        await ctx.send(f"✅ Leave message updated!\nPreview: {message.format(server_name=ctx.guild.name, user_mention=ctx.author.mention, user_name=ctx.author.name)}")
    
    @commands.command(name='setjoinrole')
    async def set_join_role(self, ctx: commands.Context, *, role_name: str):
        """Set a role to be assigned to new members (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        # Find the role by name (case-insensitive)
        role = discord.utils.find(lambda r: r.name.lower() == role_name.lower(), ctx.guild.roles)
        if not role:
            await ctx.send(f"❌ Role '{role_name}' not found in this server.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        try:
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO welcome_roles (guild_id, role_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                    ctx.guild.id, role.id
                )
            await ctx.send(f"✅ New members will be assigned the '{role.name}' role.")
            await self.log_action(ctx.guild.id, ctx.author.id, 'add_join_role',
                                 metadata={'role_id': role.id, 'role_name': role.name}, 
                                 moderator_id=ctx.author.id)
        except Exception as e:
            logger.error(f"Error adding join role: {e}")
            await ctx.send("❌ Failed to add join role.")
    
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        """Handle new member joins - assign roles and send welcome message."""
        guild_id = member.guild.id
        pool = config.get_db_pool()
        if not pool:
            return
        
        # Get guild config
        guild_config = await self.get_guild_config(guild_id)
        
        # Assign welcome roles
        async with pool.acquire() as conn:
            welcome_roles = await conn.fetch(
                "SELECT role_id FROM welcome_roles WHERE guild_id = $1",
                guild_id
            )
        
        for role_record in welcome_roles:
            role = member.guild.get_role(role_record['role_id'])
            if role:
                try:
                    await safe_add_roles(member, role)
                    logger.info(f"Assigned role {role.name} to {member.name} in guild {guild_id}")
                except discord.Forbidden:
                    logger.warning(f"Missing permissions to assign role {role.name} to {member.name}")
        
        # Send welcome message if enabled
        if guild_config.get('welcome_message_enabled') and guild_config.get('welcome_channel_id'):
            welcome_channel = member.guild.get_channel(guild_config['welcome_channel_id'])
            if welcome_channel:
                try:
                    welcome_text = guild_config.get('welcome_message_text', 'Welcome to {server_name}, {user_mention}! 🎉')
                    formatted_message = welcome_text.format(
                        server_name=member.guild.name,
                        user_mention=member.mention,
                        user_name=member.name
                    )
                    await safe_send(welcome_channel, formatted_message)
                except discord.Forbidden:
                    logger.warning(f"Missing permissions to send welcome message in guild {guild_id}")
    
    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        """Handle member leaves - send goodbye message."""
        guild_id = member.guild.id
        pool = config.get_db_pool()
        if not pool:
            return
        
        guild_config = await self.get_guild_config(guild_id)
        
        # Send leave message if enabled
        if guild_config.get('leave_message_enabled') and guild_config.get('leave_channel_id'):
            leave_channel = member.guild.get_channel(guild_config['leave_channel_id'])
            if leave_channel:
                try:
                    leave_text = guild_config.get('leave_message_text', 'Goodbye {user_name}, thanks for being part of {server_name}! 👋')
                    formatted_message = leave_text.format(
                        server_name=member.guild.name,
                        user_name=member.name,
                        user_mention=member.mention
                    )
                    await safe_send(leave_channel, formatted_message)
                except discord.Forbidden:
                    logger.warning(f"Missing permissions to send leave message in guild {guild_id}")


async def setup(bot: commands.Bot):
    """Load the Moderation cog."""
    await bot.add_cog(Moderation(bot))
