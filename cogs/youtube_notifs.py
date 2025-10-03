import discord
from discord.ext import commands, tasks
import aiohttp
import asyncio
import os
import logging
from datetime import datetime
from typing import Optional
import config

logger = logging.getLogger(__name__)

class YouTubeNotifications(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.youtube_api_key = os.getenv('YOUTUBE_API_KEY')
        self.polling_task.start()
    
    def cog_unload(self):
        self.polling_task.cancel()
    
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
    
    @tasks.loop(minutes=5)
    async def polling_task(self):
        if not self.youtube_api_key:
            return
        
        pool = config.get_db_pool()
        if not pool:
            return
        
        try:
            async with pool.acquire() as conn:
                notif_configs = await conn.fetch(
                    "SELECT * FROM youtube_notifs"
                )
            
            for config_row in notif_configs:
                await self.check_channel_for_new_video(config_row)
        
        except Exception as e:
            logger.error(f"Error in YouTube polling task: {e}")
    
    @polling_task.before_loop
    async def before_polling(self):
        await self.bot.wait_until_ready()
    
    async def check_channel_for_new_video(self, notif_config):
        if not self.youtube_api_key:
            return
        
        guild_id = notif_config['guild_id']
        yt_channel_id = notif_config['yt_channel_id']
        last_video_id = notif_config['last_video_id']
        
        try:
            url = f"https://www.googleapis.com/youtube/v3/search"
            params = {
                'key': self.youtube_api_key,
                'channelId': yt_channel_id,
                'part': 'snippet',
                'order': 'date',
                'maxResults': 1,
                'type': 'video'
            }
            
            async with aiohttp.ClientSession() as session:
                async with session.get(url, params=params) as response:
                    if response.status == 200:
                        data = await response.json()
                        
                        if 'items' in data and len(data['items']) > 0:
                            latest_video = data['items'][0]
                            video_id = latest_video['id']['videoId']
                            
                            if video_id != last_video_id:
                                await self.send_notification(notif_config, video_id)
                                
                                pool = config.get_db_pool()
                                if pool:
                                    async with pool.acquire() as conn:
                                        await conn.execute(
                                            "UPDATE youtube_notifs SET last_video_id = $1 WHERE guild_id = $2 AND name = $3",
                                            video_id, guild_id, notif_config['name']
                                        )
                    
                    elif response.status == 403:
                        logger.warning(f"YouTube API quota exceeded or invalid key")
                    else:
                        logger.error(f"YouTube API error: {response.status}")
        
        except Exception as e:
            logger.error(f"Error checking YouTube channel {yt_channel_id}: {e}")
    
    async def send_notification(self, notif_config, video_id: str):
        try:
            guild = self.bot.get_guild(notif_config['guild_id'])
            if not guild:
                return
            
            channel = guild.get_channel(notif_config['target_channel_id'])
            if not channel:
                return
            
            video_url = f"https://www.youtube.com/watch?v={video_id}"
            message = f"{notif_config['message_template']} {video_url}"
            
            await channel.send(message)
            logger.info(f"Sent YouTube notification to guild {guild.id}, channel {channel.id}")
        
        except Exception as e:
            logger.error(f"Error sending YouTube notification: {e}")
    
    @commands.command(name='addyoutubenotif')
    async def add_youtube_notif(self, ctx: commands.Context, name: str, message_template: str, yt_channel_id: str, discord_channel: discord.TextChannel):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        if not self.youtube_api_key:
            await ctx.send("❌ YouTube API key is not configured. Please set YOUTUBE_API_KEY environment variable.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO youtube_notifs (guild_id, name, yt_channel_id, message_template, target_channel_id, last_video_id)
                   VALUES ($1, $2, $3, $4, $5, NULL)
                   ON CONFLICT (guild_id, name)
                   DO UPDATE SET yt_channel_id = $3, message_template = $4, target_channel_id = $5""",
                ctx.guild.id, name, yt_channel_id, message_template, discord_channel.id
            )
        
        await ctx.send(f"✅ YouTube notification '{name}' configured for channel ID {yt_channel_id}. Will post to {discord_channel.mention}.")
    
    @commands.command(name='removeyoutubenotif')
    async def remove_youtube_notif(self, ctx: commands.Context, name: str):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            result = await conn.execute(
                "DELETE FROM youtube_notifs WHERE guild_id = $1 AND name = $2",
                ctx.guild.id, name
            )
        
        if result == "DELETE 0":
            await ctx.send(f"❌ YouTube notification '{name}' not found.")
        else:
            await ctx.send(f"✅ Removed YouTube notification '{name}'.")
    
    @commands.command(name='youtubenotifs')
    async def list_youtube_notifs(self, ctx: commands.Context):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            notifs = await conn.fetch(
                "SELECT * FROM youtube_notifs WHERE guild_id = $1",
                ctx.guild.id
            )
        
        if not notifs:
            await ctx.send("📋 No YouTube notifications configured yet. Use `!addyoutubenotif` to add one.")
            return
        
        message = "📋 **YouTube Notifications:**\n"
        for notif in notifs:
            channel = ctx.guild.get_channel(notif['target_channel_id'])
            channel_name = channel.mention if channel else f"Unknown ({notif['target_channel_id']})"
            message += f"• **{notif['name']}**: Channel ID `{notif['yt_channel_id']}` → {channel_name}\n"
        
        await ctx.send(message)

async def setup(bot: commands.Bot):
    await bot.add_cog(YouTubeNotifications(bot))
