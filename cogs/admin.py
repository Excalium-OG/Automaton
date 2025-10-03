"""
Admin Cog - Phase 2
Provides administrative tools like configuration export.
"""

import discord
from discord.ext import commands
import logging
import json
from datetime import datetime
import io
import config

logger = logging.getLogger(__name__)


class Admin(commands.Cog):
    """Administrative tools for server management."""
    
    def __init__(self, bot: commands.Bot):
        self.bot = bot
    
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
    
    @commands.command(name='exportconfig')
    async def export_config(self, ctx: commands.Context):
        """Export server configuration as JSON (admin only)."""
        if not ctx.author.guild_permissions.administrator:
            await ctx.send("❌ This command requires administrator permissions.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        export_data = {
            "guild_id": ctx.guild.id,
            "guild_name": ctx.guild.name,
            "export_timestamp": datetime.utcnow().isoformat(),
            "configuration": {}
        }
        
        async with pool.acquire() as conn:
            # Guild config
            guild_config = await conn.fetchrow(
                "SELECT * FROM guild_config WHERE guild_id = $1",
                ctx.guild.id
            )
            if guild_config:
                export_data["configuration"]["guild_config"] = dict(guild_config)
            
            # Staff roles
            staff_roles = await conn.fetch(
                "SELECT role_id FROM staff_roles WHERE guild_id = $1",
                ctx.guild.id
            )
            export_data["configuration"]["staff_roles"] = [
                {"role_id": row['role_id'], "role_name": ctx.guild.get_role(row['role_id']).name if ctx.guild.get_role(row['role_id']) else "Unknown"}
                for row in staff_roles
            ]
            
            # Welcome roles
            welcome_roles = await conn.fetch(
                "SELECT role_id FROM welcome_roles WHERE guild_id = $1",
                ctx.guild.id
            )
            export_data["configuration"]["welcome_roles"] = [
                {"role_id": row['role_id'], "role_name": ctx.guild.get_role(row['role_id']).name if ctx.guild.get_role(row['role_id']) else "Unknown"}
                for row in welcome_roles
            ]
            
            # Censor words
            censor_words = await conn.fetch(
                "SELECT word FROM censor_words WHERE guild_id = $1",
                ctx.guild.id
            )
            export_data["configuration"]["censor_words"] = [row['word'] for row in censor_words]
            
            # XP booster roles
            booster_roles = await conn.fetch(
                "SELECT role_id, multiplier, is_exclusion FROM xp_booster_roles WHERE guild_id = $1",
                ctx.guild.id
            )
            export_data["configuration"]["xp_booster_roles"] = [
                {
                    "role_id": row['role_id'],
                    "role_name": ctx.guild.get_role(row['role_id']).name if ctx.guild.get_role(row['role_id']) else "Unknown",
                    "multiplier": float(row['multiplier']),
                    "is_exclusion": row['is_exclusion']
                }
                for row in booster_roles
            ]
            
            # Scheduled boosters
            scheduled = await conn.fetch(
                "SELECT name, start_time, end_time, multiplier FROM scheduled_boosters WHERE guild_id = $1",
                ctx.guild.id
            )
            export_data["configuration"]["scheduled_boosters"] = [
                {
                    "name": row['name'],
                    "start_time": row['start_time'].isoformat(),
                    "end_time": row['end_time'].isoformat(),
                    "multiplier": float(row['multiplier'])
                }
                for row in scheduled
            ]
            
            # Level roles
            level_roles = await conn.fetch(
                "SELECT role_id, level_threshold FROM level_roles WHERE guild_id = $1",
                ctx.guild.id
            )
            export_data["configuration"]["level_roles"] = [
                {
                    "role_id": row['role_id'],
                    "role_name": ctx.guild.get_role(row['role_id']).name if ctx.guild.get_role(row['role_id']) else "Unknown",
                    "level_threshold": row['level_threshold']
                }
                for row in level_roles
            ]
        
        # Convert to JSON
        json_output = json.dumps(export_data, indent=2, default=str)
        
        # Check size - Discord has message limits
        if len(json_output) < 1900:
            await ctx.send(f"```json\n{json_output}\n```")
        else:
            # Send as file using BytesIO for proper file-like interface
            buffer = io.BytesIO(json_output.encode('utf-8'))
            file = discord.File(
                fp=buffer,
                filename=f"config_export_{ctx.guild.id}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.json"
            )
            await ctx.send("Configuration export (file attached):", file=file)


async def setup(bot: commands.Bot):
    """Load the Admin cog."""
    await bot.add_cog(Admin(bot))
