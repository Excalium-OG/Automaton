"""
Leveling System Cog - Phase 2
Handles XP awarding, level progression, booster roles, and scheduled boosters.
"""

import discord
from discord.ext import commands
from apscheduler.schedulers.asyncio import AsyncIOScheduler
import logging
import random
import math
from datetime import datetime, timezone
from typing import Optional, Dict, Tuple
import config
from PIL import Image, ImageDraw, ImageFont
import aiohttp
import io

logger = logging.getLogger(__name__)

# Safe Discord API wrappers
async def safe_send(channel, content: str):
    """Safely send a message with retry logic."""
    from utils.rate_limiter import retry_with_backoff
    return await retry_with_backoff(channel.send, content)

async def safe_add_roles(member, *roles):
    """Safely add roles with retry logic."""
    from utils.rate_limiter import retry_with_backoff
    return await retry_with_backoff(member.add_roles, *roles)


class Leveling(commands.Cog):
    """XP and leveling system with boosters and role rewards."""
    
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.scheduler = AsyncIOScheduler()
        self.xp_cooldowns: Dict[Tuple[int, int], datetime] = {}
    
    async def is_staff(self, ctx: commands.Context) -> bool:
        """Check if user is staff (admin or has staff role)."""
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
    
    async def get_guild_config(self, guild_id: int) -> dict:
        """Get guild leveling configuration."""
        pool = config.get_db_pool()
        if not pool:
            return {}
        
        async with pool.acquire() as conn:
            config_row = await conn.fetchrow(
                "SELECT * FROM guild_config WHERE guild_id = $1",
                guild_id
            )
        
        return dict(config_row) if config_row else {}
    
    async def ensure_guild_config(self, guild_id: int):
        """Ensure guild config exists."""
        pool = config.get_db_pool()
        if not pool:
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO guild_config (guild_id) VALUES ($1) ON CONFLICT (guild_id) DO NOTHING",
                guild_id
            )
    
    def calculate_level_from_xp(self, xp: int, multiplier: float = 1.0) -> int:
        """Calculate level from XP using scaling formula."""
        # Formula: level = floor(sqrt(xp / (100 * multiplier)))
        if xp < 0:
            return 1
        return max(1, int(math.sqrt(xp / (100 * multiplier))))
    
    def calculate_xp_for_level(self, level: int, multiplier: float = 1.0) -> int:
        """Calculate XP required for a specific level."""
        # Inverse: xp = level^2 * 100 * multiplier
        return int((level ** 2) * 100 * multiplier)
    
    async def get_active_multiplier(self, guild_id: int, user_roles: list) -> float:
        """Calculate total XP multiplier from boosters and scheduled events."""
        pool = config.get_db_pool()
        if not pool:
            return 1.0
        
        multiplier = 1.0
        
        async with pool.acquire() as conn:
            # Check for exclusion roles first
            role_ids = [role.id for role in user_roles]
            if role_ids:
                exclusion = await conn.fetchrow(
                    "SELECT 1 FROM xp_booster_roles WHERE guild_id = $1 AND role_id = ANY($2) AND is_exclusion = TRUE",
                    guild_id, role_ids
                )
                if exclusion:
                    return 0.0
            
            # Get highest booster role multiplier
            if role_ids:
                booster = await conn.fetchrow(
                    "SELECT MAX(multiplier) as max_mult FROM xp_booster_roles WHERE guild_id = $1 AND role_id = ANY($2) AND is_exclusion = FALSE",
                    guild_id, role_ids
                )
                if booster and booster['max_mult']:
                    multiplier *= booster['max_mult']
            
            # Get active scheduled boosters
            now = datetime.now(timezone.utc)
            scheduled = await conn.fetchrow(
                "SELECT MAX(multiplier) as max_mult FROM scheduled_boosters WHERE guild_id = $1 AND start_time <= $2 AND end_time >= $2",
                guild_id, now
            )
            if scheduled and scheduled['max_mult']:
                multiplier *= scheduled['max_mult']
        
        return multiplier
    
    async def award_xp(self, guild_id: int, user_id: int, base_xp: int, user_roles: list):
        """Award XP to a user with multipliers applied."""
        base_xp = max(0, base_xp)
        
        multiplier = await self.get_active_multiplier(guild_id, user_roles)
        multiplier = max(0.0, multiplier)
        
        if multiplier == 0.0:
            return
        
        xp_to_award = max(0, int(base_xp * multiplier))
        
        if xp_to_award <= 0:
            return
        
        pool = config.get_db_pool()
        if not pool:
            return
        
        async with pool.acquire() as conn:
            # Get current XP and level
            user_xp = await conn.fetchrow(
                "SELECT xp, level FROM user_xp WHERE guild_id = $1 AND user_id = $2",
                guild_id, user_id
            )
            
            old_level = user_xp['level'] if user_xp else 1
            old_xp = max(0, user_xp['xp']) if user_xp else 0
            new_xp = max(0, old_xp + xp_to_award)
            
            # Get scaling multiplier
            guild_config = await self.get_guild_config(guild_id)
            scaling = max(0.1, guild_config.get('level_scaling_multiplier', 1.0))
            new_level = self.calculate_level_from_xp(new_xp, scaling)
            
            # Update XP
            await conn.execute(
                """INSERT INTO user_xp (guild_id, user_id, xp, level, last_xp_ts)
                   VALUES ($1, $2, $3, $4, $5)
                   ON CONFLICT (guild_id, user_id)
                   DO UPDATE SET xp = $3, level = $4, last_xp_ts = $5""",
                guild_id, user_id, new_xp, new_level, datetime.now(timezone.utc)
            )
            
            # Check for level up and role rewards
            if new_level > old_level:
                await self.handle_level_up(guild_id, user_id, old_level, new_level)
    
    async def handle_level_up(self, guild_id: int, user_id: int, old_level: int, new_level: int):
        """Handle level up event and assign role rewards."""
        logger.info(f"User {user_id} leveled up from {old_level} to {new_level} in guild {guild_id}")
        
        pool = config.get_db_pool()
        if not pool:
            return
        
        # Get level roles to assign
        async with pool.acquire() as conn:
            roles_to_assign = await conn.fetch(
                "SELECT role_id FROM level_roles WHERE guild_id = $1 AND level_threshold <= $2 AND level_threshold > $3",
                guild_id, new_level, old_level
            )
        
        if roles_to_assign:
            guild = self.bot.get_guild(guild_id)
            if guild:
                member = guild.get_member(user_id)
                if member:
                    for role_row in roles_to_assign:
                        role = guild.get_role(role_row['role_id'])
                        if role:
                            try:
                                await safe_add_roles(member, role)
                                logger.info(f"Assigned role {role.name} to {member.name} for reaching level {new_level}")
                            except discord.Forbidden:
                                logger.warning(f"Missing permissions to assign role {role.name}")
    
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """Award XP for messages."""
        if message.author.bot:
            return
        
        if not message.guild:
            return
        
        guild_config = await self.get_guild_config(message.guild.id)
        if not guild_config.get('leveling_enabled', True):
            return
        
        # Check cooldown
        cooldown_key = (message.guild.id, message.author.id)
        cooldown_seconds = guild_config.get('message_xp_cooldown', 60)
        now = datetime.now(timezone.utc)
        
        if cooldown_key in self.xp_cooldowns:
            time_diff = (now - self.xp_cooldowns[cooldown_key]).total_seconds()
            if time_diff < cooldown_seconds:
                return
        
        # Award XP
        xp_min = guild_config.get('message_xp_min', 25)
        xp_max = guild_config.get('message_xp_max', 50)
        base_xp = random.randint(xp_min, xp_max)
        
        await self.award_xp(message.guild.id, message.author.id, base_xp, message.author.roles)
        self.xp_cooldowns[cooldown_key] = now
    
    @commands.Cog.listener()
    async def on_reaction_add(self, reaction: discord.Reaction, user: discord.User):
        """Award XP to message author when someone reacts."""
        if user.bot:
            return
        
        if not reaction.message.guild:
            return
        
        if reaction.message.author.bot:
            return
        
        if user.id == reaction.message.author.id:
            return
        
        guild_config = await self.get_guild_config(reaction.message.guild.id)
        if not guild_config.get('leveling_enabled', True):
            return
        
        # Check cooldown for reaction XP
        cooldown_key = (reaction.message.guild.id, reaction.message.author.id)
        cooldown_seconds = guild_config.get('message_xp_cooldown', 60)
        now = datetime.now(timezone.utc)
        
        if cooldown_key in self.xp_cooldowns:
            time_diff = (now - self.xp_cooldowns[cooldown_key]).total_seconds()
            if time_diff < cooldown_seconds:
                return
        
        # Award reaction XP to message author
        xp_min = guild_config.get('reaction_xp_min', 5)
        xp_max = guild_config.get('reaction_xp_max', 15)
        base_xp = random.randint(xp_min, xp_max)
        
        await self.award_xp(reaction.message.guild.id, reaction.message.author.id, base_xp, reaction.message.author.roles)
        self.xp_cooldowns[cooldown_key] = now
    
    # Staff Commands
    
    @commands.command(name='messagexprange')
    async def set_message_xp_range(self, ctx: commands.Context, min_xp: int, max_xp: int):
        """Set XP range for messages (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        if min_xp < 0 or max_xp < min_xp:
            await ctx.send("❌ Invalid XP range. Min must be >= 0 and max must be >= min.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET message_xp_min = $1, message_xp_max = $2 WHERE guild_id = $3",
                min_xp, max_xp, ctx.guild.id
            )
        
        await ctx.send(f"✅ Message XP range set to {min_xp}-{max_xp}.")
    
    @commands.command(name='messagexpcooldown')
    async def set_message_xp_cooldown(self, ctx: commands.Context, seconds: int):
        """Set XP cooldown in seconds (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        if seconds < 0:
            await ctx.send("❌ Cooldown must be >= 0 seconds.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET message_xp_cooldown = $1 WHERE guild_id = $2",
                seconds, ctx.guild.id
            )
        
        await ctx.send(f"✅ Message XP cooldown set to {seconds} seconds.")
    
    @commands.command(name='levelscaling')
    async def set_level_scaling(self, ctx: commands.Context, multiplier: float):
        """Set level scaling multiplier (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        if multiplier <= 0:
            await ctx.send("❌ Multiplier must be > 0.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET level_scaling_multiplier = $1 WHERE guild_id = $2",
                multiplier, ctx.guild.id
            )
        
        await ctx.send(f"✅ Level scaling multiplier set to {multiplier}.")
    
    @commands.command(name='eventxp')
    async def set_event_xp(self, ctx: commands.Context, min_xp: int, max_xp: int):
        """Set XP range for events (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        if min_xp < 0 or max_xp < min_xp:
            await ctx.send("❌ Invalid XP range.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET event_xp_min = $1, event_xp_max = $2 WHERE guild_id = $3",
                min_xp, max_xp, ctx.guild.id
            )
        
        await ctx.send(f"✅ Event XP range set to {min_xp}-{max_xp}.")
    
    @commands.command(name='reactionxp')
    async def set_reaction_xp(self, ctx: commands.Context, min_xp: int, max_xp: int):
        """Set XP range for reactions (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        if min_xp < 0 or max_xp < min_xp:
            await ctx.send("❌ Invalid XP range.")
            return
        
        await self.ensure_guild_config(ctx.guild.id)
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_config SET reaction_xp_min = $1, reaction_xp_max = $2 WHERE guild_id = $3",
                min_xp, max_xp, ctx.guild.id
            )
        
        await ctx.send(f"✅ Reaction XP range set to {min_xp}-{max_xp}.")
    
    @commands.command(name='boosterrole')
    async def add_booster_role(self, ctx: commands.Context, role_name: str, multiplier: float):
        """Add a role with XP multiplier (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        role = discord.utils.find(lambda r: r.name.lower() == role_name.lower(), ctx.guild.roles)
        if not role:
            await ctx.send(f"❌ Role '{role_name}' not found.")
            return
        
        if multiplier < 0:
            await ctx.send("❌ Multiplier must be >= 0. Use 0 for exclusion roles.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        is_exclusion = (multiplier == 0.0)
        
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO xp_booster_roles (guild_id, role_id, multiplier, is_exclusion)
                   VALUES ($1, $2, $3, $4)
                   ON CONFLICT (guild_id, role_id)
                   DO UPDATE SET multiplier = $3, is_exclusion = $4""",
                ctx.guild.id, role.id, multiplier, is_exclusion
            )
        
        if is_exclusion:
            await ctx.send(f"✅ Role '{role.name}' set as XP exclusion role.")
        else:
            await ctx.send(f"✅ Role '{role.name}' set with {multiplier}x XP multiplier.")
    
    @commands.command(name='boosterroles')
    async def list_booster_roles(self, ctx: commands.Context):
        """List all booster roles (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            boosters = await conn.fetch(
                "SELECT role_id, multiplier, is_exclusion FROM xp_booster_roles WHERE guild_id = $1 ORDER BY multiplier DESC",
                ctx.guild.id
            )
        
        if not boosters:
            await ctx.send("No booster roles configured.")
            return
        
        lines = ["**XP Booster Roles:**"]
        for booster in boosters:
            role = ctx.guild.get_role(booster['role_id'])
            role_name = role.name if role else f"Unknown ({booster['role_id']})"
            if booster['is_exclusion']:
                lines.append(f"• {role_name}: Exclusion (no XP)")
            else:
                lines.append(f"• {role_name}: {booster['multiplier']}x")
        
        await ctx.send("\n".join(lines))
    
    @commands.command(name='boosterroleremove')
    async def remove_booster_role(self, ctx: commands.Context, *, role_name: str):
        """Remove a booster role (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        role = discord.utils.find(lambda r: r.name.lower() == role_name.lower(), ctx.guild.roles)
        if not role:
            await ctx.send(f"❌ Role '{role_name}' not found.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            result = await conn.execute(
                "DELETE FROM xp_booster_roles WHERE guild_id = $1 AND role_id = $2",
                ctx.guild.id, role.id
            )
        
        if result == "DELETE 0":
            await ctx.send(f"❌ Role '{role.name}' is not a booster role.")
        else:
            await ctx.send(f"✅ Removed booster role '{role.name}'.")
    
    @commands.command(name='scheduledbooster')
    async def add_scheduled_booster(self, ctx: commands.Context, name: str, start_iso: str, end_iso: str, multiplier: float):
        """Add a scheduled XP booster (staff only). Times in ISO format."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        try:
            start_time = datetime.fromisoformat(start_iso.replace('Z', '+00:00'))
            end_time = datetime.fromisoformat(end_iso.replace('Z', '+00:00'))
        except ValueError:
            await ctx.send("❌ Invalid datetime format. Use ISO format: 2025-10-03T12:00:00")
            return
        
        if end_time <= start_time:
            await ctx.send("❌ End time must be after start time.")
            return
        
        if multiplier <= 0:
            await ctx.send("❌ Multiplier must be > 0.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO scheduled_boosters (guild_id, name, start_time, end_time, multiplier)
                   VALUES ($1, $2, $3, $4, $5)
                   ON CONFLICT (guild_id, name)
                   DO UPDATE SET start_time = $3, end_time = $4, multiplier = $5""",
                ctx.guild.id, name, start_time, end_time, multiplier
            )
        
        await ctx.send(f"✅ Scheduled booster '{name}' set: {multiplier}x from {start_iso} to {end_iso}.")
    
    @commands.command(name='scheduledboosterremove')
    async def remove_scheduled_booster(self, ctx: commands.Context, name: str):
        """Remove a scheduled booster (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            result = await conn.execute(
                "DELETE FROM scheduled_boosters WHERE guild_id = $1 AND name = $2",
                ctx.guild.id, name
            )
        
        if result == "DELETE 0":
            await ctx.send(f"❌ Scheduled booster '{name}' not found.")
        else:
            await ctx.send(f"✅ Removed scheduled booster '{name}'.")
    
    @commands.command(name='levelrole')
    async def add_level_role(self, ctx: commands.Context, role: discord.Role, level: int):
        """Assign a role reward at a specific level (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        if level < 1:
            await ctx.send("❌ Level must be >= 1.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO level_roles (guild_id, role_id, level_threshold)
                   VALUES ($1, $2, $3)
                   ON CONFLICT (guild_id, role_id)
                   DO UPDATE SET level_threshold = $3""",
                ctx.guild.id, role.id, level
            )
        
        await ctx.send(f"✅ Role '{role.name}' will be awarded at level {level}.")
    
    @commands.command(name='levelroles')
    async def list_level_roles(self, ctx: commands.Context):
        """List all level role rewards (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            level_roles = await conn.fetch(
                """SELECT role_id, level_threshold FROM level_roles 
                   WHERE guild_id = $1 ORDER BY level_threshold ASC""",
                ctx.guild.id
            )
        
        if not level_roles:
            await ctx.send("📋 No level roles configured yet. Use `!levelrole <role> <level>` to add one.")
            return
        
        message = "📋 **Level Role Rewards:**\n"
        for lr in level_roles:
            role = ctx.guild.get_role(lr['role_id'])
            role_name = role.name if role else f"Unknown Role ({lr['role_id']})"
            message += f"• Level {lr['level_threshold']}: {role_name}\n"
        
        await ctx.send(message)
    
    @commands.command(name='levelroleremove')
    async def remove_level_role(self, ctx: commands.Context, role: discord.Role):
        """Remove a level role reward (staff only)."""
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            result = await conn.execute(
                "DELETE FROM level_roles WHERE guild_id = $1 AND role_id = $2",
                ctx.guild.id, role.id
            )
        
        if result == "DELETE 0":
            await ctx.send(f"❌ Role '{role.name}' is not configured as a level reward.")
        else:
            await ctx.send(f"✅ Removed level role reward for '{role.name}'.")
    
    @commands.command(name='enableleveling')
    async def enable_leveling(self, ctx: commands.Context):
        """Enable the leveling system (staff only)."""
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
                "UPDATE guild_config SET leveling_enabled = TRUE WHERE guild_id = $1",
                ctx.guild.id
            )
        
        await ctx.send("✅ Leveling system enabled.")
    
    @commands.command(name='disableleveling')
    async def disable_leveling(self, ctx: commands.Context):
        """Disable the leveling system (staff only)."""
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
                "UPDATE guild_config SET leveling_enabled = FALSE WHERE guild_id = $1",
                ctx.guild.id
            )
        
        await ctx.send("✅ Leveling system disabled.")
    
    # Member Commands
    
    async def generate_levelcheck_image(self, target: discord.Member, current_xp: int, current_level: int, xp_progress: int, xp_needed: int, rank: int, total_users: int) -> io.BytesIO:
        """Generate a visual levelcheck image with user avatar, level, XP, and progress bar."""
        width, height = 480, 150
        img = Image.new('RGB', (width, height), color=(40, 40, 50))
        draw = ImageDraw.Draw(img)
        
        try:
            font_large = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 36)
            font_medium = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 24)
            font_small = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 18)
        except Exception:
            font_large = font_medium = font_small = None
        
        try:
            avatar_data = await target.display_avatar.read()
            avatar_img = Image.open(io.BytesIO(avatar_data)).resize((100, 100))
            
            mask = Image.new('L', (100, 100), 0)
            mask_draw = ImageDraw.Draw(mask)
            mask_draw.ellipse((0, 0, 100, 100), fill=255)
            
            img.paste(avatar_img, (20, 25), mask)
        except Exception as e:
            logger.error(f"Error loading avatar: {e}")
        
        progress_percentage = int(100 * xp_progress / xp_needed) if xp_needed > 0 else 0
        progress_percentage = max(0, min(100, progress_percentage))
        
        draw.text((140, 15), target.display_name[:15], fill=(255, 255, 255), font=font_large)
        draw.text((140, 55), f"Level {current_level}", fill=(100, 200, 255), font=font_medium)
        draw.text((140, 85), f"#{rank} of {total_users} users", fill=(200, 200, 200), font=font_small)
        
        bar_x, bar_y = 140, 115
        bar_width, bar_height = 320, 25
        
        draw.rectangle([bar_x, bar_y, bar_x + bar_width, bar_y + bar_height], outline=(100, 100, 100), width=2)
        
        if progress_percentage > 0:
            filled_width = int(bar_width * progress_percentage / 100)
            for i in range(filled_width):
                ratio = i / bar_width
                r = int(50 + (100 * ratio))
                g = int(200 + (55 * ratio))
                b = 50
                draw.line([(bar_x + 2 + i, bar_y + 2), (bar_x + 2 + i, bar_y + bar_height - 2)], fill=(r, g, b))
        
        xp_text = f"{max(0, xp_progress):,} / {xp_needed:,} XP ({progress_percentage}%)"
        draw.text((bar_x + 10, bar_y + 5), xp_text, fill=(255, 255, 255), font=font_small)
        
        output = io.BytesIO()
        img.save(output, format='PNG')
        output.seek(0)
        return output
    
    @commands.command(name='levelcheck')
    async def check_level(self, ctx: commands.Context, user: Optional[discord.Member] = None):
        """Check your level or another user's level (with visual image)."""
        target = user or ctx.author
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            user_xp = await conn.fetchrow(
                "SELECT xp, level FROM user_xp WHERE guild_id = $1 AND user_id = $2",
                ctx.guild.id, target.id
            )
        
        if not user_xp:
            await ctx.send(f"{target.display_name} hasn't earned any XP yet.")
            return
        
        guild_config = await self.get_guild_config(ctx.guild.id)
        scaling = guild_config.get('level_scaling_multiplier', 1.0)
        
        current_level = user_xp['level']
        current_xp = user_xp['xp']
        xp_for_current = self.calculate_xp_for_level(current_level, scaling)
        xp_for_next = self.calculate_xp_for_level(current_level + 1, scaling)
        xp_progress = max(0, current_xp - xp_for_current)
        xp_needed = xp_for_next - xp_for_current
        
        async with pool.acquire() as conn:
            all_users = await conn.fetch(
                "SELECT user_id, xp FROM user_xp WHERE guild_id = $1 ORDER BY xp DESC",
                ctx.guild.id
            )
        
        rank = next((i + 1 for i, u in enumerate(all_users) if u['user_id'] == target.id), 0)
        total_users = len(all_users)
        
        image_bytes = await self.generate_levelcheck_image(
            target, current_xp, current_level, xp_progress, xp_needed, rank, total_users
        )
        
        file = discord.File(image_bytes, filename='levelcheck.png')
        await ctx.send(file=file)
    
    @commands.command(name='levelleaderboard')
    async def level_leaderboard(self, ctx: commands.Context):
        """Show the top 10 users by XP."""
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            top_users = await conn.fetch(
                "SELECT user_id, xp, level FROM user_xp WHERE guild_id = $1 ORDER BY xp DESC LIMIT 10",
                ctx.guild.id
            )
        
        if not top_users:
            await ctx.send("No users have earned XP yet.")
            return
        
        lines = ["**🏆 XP Leaderboard**"]
        for i, user_data in enumerate(top_users, 1):
            member = ctx.guild.get_member(user_data['user_id'])
            name = member.display_name if member else f"Unknown ({user_data['user_id']})"
            lines.append(f"{i}. {name} - Level {user_data['level']} ({user_data['xp']:,} XP)")
        
        await ctx.send("\n".join(lines))


async def setup(bot: commands.Bot):
    """Load the Leveling cog."""
    await bot.add_cog(Leveling(bot))
