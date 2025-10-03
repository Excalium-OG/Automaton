import discord
from discord.ext import commands, tasks
from discord import app_commands
import logging
from datetime import datetime
from typing import Optional
import config

logger = logging.getLogger(__name__)

class ScheduleModal(discord.ui.Modal, title='Schedule a Message'):
    name_input = discord.ui.TextInput(
        label='Schedule Name',
        placeholder='e.g., weekly-announcement',
        required=True,
        max_length=50
    )
    
    message_input = discord.ui.TextInput(
        label='Message Content',
        placeholder='Enter your message here...',
        required=True,
        style=discord.TextStyle.paragraph,
        max_length=2000
    )
    
    datetime_input = discord.ui.TextInput(
        label='Date/Time (ISO 8601 format)',
        placeholder='2025-10-05T14:30:00',
        required=True,
        max_length=50
    )
    
    channel_input = discord.ui.TextInput(
        label='Channel ID',
        placeholder='Enter channel ID',
        required=True,
        max_length=20
    )
    
    image_input = discord.ui.TextInput(
        label='Image URL (optional)',
        placeholder='https://example.com/image.png',
        required=False,
        max_length=500
    )
    
    async def on_submit(self, interaction: discord.Interaction):
        try:
            scheduled_dt = datetime.fromisoformat(self.datetime_input.value)
        except ValueError:
            await interaction.response.send_message(
                "❌ Invalid date/time format. Use ISO 8601 format (e.g., 2025-10-05T14:30:00)",
                ephemeral=True
            )
            return
        
        try:
            channel_id = int(self.channel_input.value)
            channel = interaction.guild.get_channel(channel_id)
            if not channel:
                await interaction.response.send_message(
                    f"❌ Channel with ID {channel_id} not found.",
                    ephemeral=True
                )
                return
        except ValueError:
            await interaction.response.send_message(
                "❌ Invalid channel ID. Must be a number.",
                ephemeral=True
            )
            return
        
        pool = config.get_db_pool()
        if not pool:
            await interaction.response.send_message(
                "❌ Database not available.",
                ephemeral=True
            )
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO scheduled_messages (guild_id, name, channel_id, message, image_url, scheduled_ts, created_by)
                   VALUES ($1, $2, $3, $4, $5, $6, $7)
                   ON CONFLICT (guild_id, name)
                   DO UPDATE SET channel_id = $3, message = $4, image_url = $5, scheduled_ts = $6, created_by = $7""",
                interaction.guild.id, self.name_input.value, channel_id, 
                self.message_input.value, self.image_input.value or None, 
                scheduled_dt, interaction.user.id
            )
        
        await interaction.response.send_message(
            f"✅ Scheduled message '{self.name_input.value}' will be sent to <#{channel_id}> at {scheduled_dt.isoformat()}",
            ephemeral=True
        )

class Scheduler(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.scheduler_task.start()
    
    def cog_unload(self):
        self.scheduler_task.cancel()
    
    async def is_staff(self, ctx: commands.Context) -> bool:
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
        
        staff_role_ids = [row['role_id'] for row in staff_roles]
        return any(role.id in staff_role_ids for role in ctx.author.roles)
    
    @tasks.loop(minutes=1)
    async def scheduler_task(self):
        pool = config.get_db_pool()
        if not pool:
            return
        
        try:
            async with pool.acquire() as conn:
                due_messages = await conn.fetch(
                    "SELECT * FROM scheduled_messages WHERE scheduled_ts <= $1",
                    datetime.now()
                )
            
            for msg_config in due_messages:
                await self.send_scheduled_message(msg_config)
                
                async with pool.acquire() as conn:
                    await conn.execute(
                        "DELETE FROM scheduled_messages WHERE guild_id = $1 AND name = $2",
                        msg_config['guild_id'], msg_config['name']
                    )
        
        except Exception as e:
            logger.error(f"Error in scheduler task: {e}")
    
    @scheduler_task.before_loop
    async def before_scheduler(self):
        await self.bot.wait_until_ready()
    
    async def send_scheduled_message(self, msg_config):
        try:
            guild = self.bot.get_guild(msg_config['guild_id'])
            if not guild:
                return
            
            channel = guild.get_channel(msg_config['channel_id'])
            if not channel:
                return
            
            if msg_config['image_url']:
                embed = discord.Embed(description=msg_config['message'])
                embed.set_image(url=msg_config['image_url'])
                await channel.send(embed=embed)
            else:
                await channel.send(msg_config['message'])
            
            logger.info(f"Sent scheduled message '{msg_config['name']}' to guild {guild.id}")
        
        except Exception as e:
            logger.error(f"Error sending scheduled message: {e}")
    
    @commands.command(name='schedulemessage')
    async def schedule_message(self, ctx: commands.Context):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        if not isinstance(ctx.channel, discord.TextChannel):
            await ctx.send("❌ This command can only be used in a text channel.")
            return
        
        modal = ScheduleModal()
        
        try:
            await ctx.send("✨ Please check your DMs for the scheduling form!", delete_after=5)
            await ctx.author.send("Please fill out this form to schedule a message:")
            
            await ctx.send("⚠️ Note: Discord modals require slash commands. Use the form I sent to your DMs, or use the manual format:\n`!schedulemessagemanual <name> <channel_id> <datetime> <message>`")
        except discord.Forbidden:
            await ctx.send("❌ I couldn't DM you. Please enable DMs from server members.")
    
    @commands.command(name='schedulemessagemanual')
    async def schedule_message_manual(self, ctx: commands.Context, name: str, channel_id: int, datetime_str: str, *, message: str):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        try:
            scheduled_dt = datetime.fromisoformat(datetime_str)
        except ValueError:
            await ctx.send("❌ Invalid date/time format. Use ISO 8601 format (e.g., 2025-10-05T14:30:00)")
            return
        
        channel = ctx.guild.get_channel(channel_id)
        if not channel:
            await ctx.send(f"❌ Channel with ID {channel_id} not found.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO scheduled_messages (guild_id, name, channel_id, message, image_url, scheduled_ts, created_by)
                   VALUES ($1, $2, $3, $4, NULL, $5, $6)
                   ON CONFLICT (guild_id, name)
                   DO UPDATE SET channel_id = $3, message = $4, scheduled_ts = $5, created_by = $6""",
                ctx.guild.id, name, channel_id, message, scheduled_dt, ctx.author.id
            )
        
        await ctx.send(f"✅ Scheduled message '{name}' will be sent to <#{channel_id}> at {scheduled_dt.isoformat()}")
    
    @commands.command(name='scheduledmessages')
    async def list_scheduled_messages(self, ctx: commands.Context):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            scheduled = await conn.fetch(
                "SELECT * FROM scheduled_messages WHERE guild_id = $1 ORDER BY scheduled_ts ASC",
                ctx.guild.id
            )
        
        if not scheduled:
            await ctx.send("📋 No scheduled messages. Use `!schedulemessagemanual` to add one.")
            return
        
        message = "📋 **Scheduled Messages:**\n"
        for msg in scheduled:
            channel = ctx.guild.get_channel(msg['channel_id'])
            channel_name = channel.mention if channel else f"Unknown ({msg['channel_id']})"
            message += f"• **{msg['name']}**: {channel_name} at {msg['scheduled_ts'].isoformat()}\n"
        
        await ctx.send(message)
    
    @commands.command(name='removescheduled')
    async def remove_scheduled_message(self, ctx: commands.Context, name: str):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            result = await conn.execute(
                "DELETE FROM scheduled_messages WHERE guild_id = $1 AND name = $2",
                ctx.guild.id, name
            )
        
        if result == "DELETE 0":
            await ctx.send(f"❌ Scheduled message '{name}' not found.")
        else:
            await ctx.send(f"✅ Removed scheduled message '{name}'.")

async def setup(bot: commands.Bot):
    await bot.add_cog(Scheduler(bot))
