"""
Invite Tracking Cog - Phase 2
Tracks invite usage and attributes new members to inviters.
"""

import discord
from discord.ext import commands
import logging
from typing import Dict, List
import config

logger = logging.getLogger(__name__)


class Invites(commands.Cog):
    """Track invite usage and show invite leaderboards."""
    
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.invite_cache: Dict[int, List[discord.Invite]] = {}
    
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
        """Get guild configuration."""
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
    
    async def cache_guild_invites(self, guild: discord.Guild):
        """Cache all invites for a guild."""
        try:
            invites = await guild.invites()
            self.invite_cache[guild.id] = invites
            logger.info(f"Cached {len(invites)} invites for guild {guild.id}")
        except discord.Forbidden:
            logger.warning(f"Missing permissions to fetch invites for guild {guild.id}")
    
    async def sync_invite_to_db(self, guild_id: int, invite: discord.Invite):
        """Sync invite data to database."""
        pool = config.get_db_pool()
        if not pool:
            return
        
        inviter_id = invite.inviter.id if invite.inviter else 0
        
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO invite_tracking (guild_id, inviter_id, invite_code, uses)
                   VALUES ($1, $2, $3, $4)
                   ON CONFLICT (guild_id, invite_code)
                   DO UPDATE SET uses = $4, inviter_id = $2""",
                guild_id, inviter_id, invite.code, invite.uses or 0
            )
    
    @commands.Cog.listener()
    async def on_ready(self):
        """Cache invites for all guilds when bot is ready."""
        for guild in self.bot.guilds:
            guild_config = await self.get_guild_config(guild.id)
            if guild_config.get('invite_tracking_enabled', False):
                await self.cache_guild_invites(guild)
    
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        """Detect which invite was used and attribute the join."""
        guild_config = await self.get_guild_config(member.guild.id)
        if not guild_config.get('invite_tracking_enabled', False):
            return
        
        # Fetch current invites
        try:
            current_invites = await member.guild.invites()
        except discord.Forbidden:
            logger.warning(f"Missing permissions to fetch invites for guild {member.guild.id}")
            return
        
        # Compare with cached invites to find which one was used
        cached_invites = self.invite_cache.get(member.guild.id, [])
        used_invite = None
        
        for current in current_invites:
            for cached in cached_invites:
                if current.code == cached.code and current.uses > cached.uses:
                    used_invite = current
                    break
            if used_invite:
                break
        
        # Update cache
        self.invite_cache[member.guild.id] = current_invites
        
        if used_invite and used_invite.inviter:
            # Attribute the join to the inviter
            pool = config.get_db_pool()
            if not pool:
                return
            
            async with pool.acquire() as conn:
                await conn.execute(
                    """INSERT INTO invite_tracking (guild_id, inviter_id, invite_code, uses, successful_joins)
                       VALUES ($1, $2, $3, $4, 1)
                       ON CONFLICT (guild_id, invite_code)
                       DO UPDATE SET uses = $4, successful_joins = invite_tracking.successful_joins + 1""",
                    member.guild.id, used_invite.inviter.id, used_invite.code, used_invite.uses
                )
            
            logger.info(f"Member {member.name} joined via invite {used_invite.code} by {used_invite.inviter.name}")
    
    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        """Decrement successful joins when a member leaves."""
        guild_config = await self.get_guild_config(member.guild.id)
        if not guild_config.get('invite_tracking_enabled', False):
            return
        
        pool = config.get_db_pool()
        if not pool:
            return
        
        # Find the invite that was used (we could enhance this with a member_joins table in future)
        # For now, we'll decrement from the most recent invite
        # Note: This is a simplified implementation
        async with pool.acquire() as conn:
            # This is a basic implementation - in production you'd want to track which specific invite each member used
            await conn.execute(
                """UPDATE invite_tracking
                   SET successful_joins = GREATEST(0, successful_joins - 1)
                   WHERE guild_id = $1
                   AND invite_code = (
                       SELECT invite_code FROM invite_tracking
                       WHERE guild_id = $1 AND successful_joins > 0
                       ORDER BY uses DESC
                       LIMIT 1
                   )""",
                member.guild.id
            )
    
    @commands.command(name='enabletracking')
    async def enable_tracking(self, ctx: commands.Context):
        """Enable invite tracking (staff only)."""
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
                "UPDATE guild_config SET invite_tracking_enabled = TRUE WHERE guild_id = $1",
                ctx.guild.id
            )
        
        # Cache invites
        await self.cache_guild_invites(ctx.guild)
        
        await ctx.send("✅ Invite tracking enabled. Caching current invites...")
    
    @commands.command(name='disabletracking')
    async def disable_tracking(self, ctx: commands.Context):
        """Disable invite tracking (staff only)."""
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
                "UPDATE guild_config SET invite_tracking_enabled = FALSE WHERE guild_id = $1",
                ctx.guild.id
            )
        
        await ctx.send("✅ Invite tracking disabled.")
    
    @commands.command(name='inviteleaderboard')
    async def invite_leaderboard(self, ctx: commands.Context):
        """Show top inviters for this server."""
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            top_inviters = await conn.fetch(
                """SELECT inviter_id, SUM(successful_joins) as total_joins
                   FROM invite_tracking
                   WHERE guild_id = $1 AND inviter_id != 0
                   GROUP BY inviter_id
                   ORDER BY total_joins DESC
                   LIMIT 10""",
                ctx.guild.id
            )
        
        if not top_inviters:
            await ctx.send("No invite data available yet.")
            return
        
        lines = ["**🎯 Invite Leaderboard**"]
        for i, inviter_data in enumerate(top_inviters, 1):
            member = ctx.guild.get_member(inviter_data['inviter_id'])
            name = member.display_name if member else f"Unknown ({inviter_data['inviter_id']})"
            lines.append(f"{i}. {name} - {inviter_data['total_joins']} successful invites")
        
        await ctx.send("\n".join(lines))


async def setup(bot: commands.Bot):
    """Load the Invites cog."""
    await bot.add_cog(Invites(bot))
