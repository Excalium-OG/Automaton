import discord
from discord.ext import commands
import os
import logging
import random
import asyncio
from datetime import datetime, timedelta, timezone
from typing import Optional
import config

try:
    from openai import AsyncOpenAI
    OPENAI_AVAILABLE = True
except ImportError:
    OPENAI_AVAILABLE = False

logger = logging.getLogger(__name__)

CANNED_RESPONSES = [
    "😂 That's what she said!",
    "🤔 Have you tried turning it off and on again?",
    "💀 Not gonna lie, that's pretty sus",
    "🎯 Shots fired!",
    "🔥 This person woke up and chose violence",
    "😎 *snorts* okay buddy",
    "🤡 Tell me you're joking without telling me you're joking",
    "👀 FBI, this comment right here",
    "💯 Based and redpilled",
    "🎪 Welcome to the circus!"
]

class TrollMode(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.openai_client = None
        
        api_key = os.getenv('OPENAI_API_KEY')
        if api_key and OPENAI_AVAILABLE:
            self.openai_client = AsyncOpenAI(api_key=api_key)
    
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
    
    async def get_troll_config(self, guild_id: int):
        pool = config.get_db_pool()
        if not pool:
            return None
        
        async with pool.acquire() as conn:
            troll_config = await conn.fetchrow(
                "SELECT * FROM troll_config WHERE guild_id = $1",
                guild_id
            )
        
        return troll_config
    
    async def ensure_troll_config(self, guild_id: int):
        pool = config.get_db_pool()
        if not pool:
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO troll_config (guild_id, enabled, cooldown_minutes, keywords)
                   VALUES ($1, FALSE, 5, '{}')
                   ON CONFLICT (guild_id) DO NOTHING""",
                guild_id
            )
    
    async def is_on_cooldown(self, guild_id: int) -> bool:
        troll_config = await self.get_troll_config(guild_id)
        if not troll_config:
            return False
        
        if not troll_config['last_troll_time']:
            return False
        
        cooldown_minutes = troll_config['cooldown_minutes']
        cooldown_end = troll_config['last_troll_time'] + timedelta(minutes=cooldown_minutes)
        
        return datetime.now(timezone.utc) < cooldown_end
    
    async def update_last_troll_time(self, guild_id: int):
        pool = config.get_db_pool()
        if not pool:
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE troll_config SET last_troll_time = $1 WHERE guild_id = $2",
                datetime.now(timezone.utc), guild_id
            )
    
    async def generate_troll_response(self, message_content: str) -> str:
        if self.openai_client:
            try:
                response = await self.openai_client.chat.completions.create(
                    model="gpt-3.5-turbo",
                    messages=[
                        {"role": "system", "content": "Respond to the following Discord message as if you are a comedic and snarky automaton from the game Helldivers 2. If the message contains the word clanker, respond more aggresively. Keep responses under 300 characters."},
                        {"role": "user", "content": message_content}
                    ],
                    max_tokens=80,
                    temperature=0.9
                )
                return response.choices[0].message.content
            except Exception as e:
                logger.error(f"Error generating ChatGPT response: {e}")
                return random.choice(CANNED_RESPONSES)
        else:
            return random.choice(CANNED_RESPONSES)
    
    async def get_random_soundboard(self, guild_id: int):
        pool = config.get_db_pool()
        if not pool:
            return None
        
        async with pool.acquire() as conn:
            sounds = await conn.fetch(
                "SELECT * FROM troll_soundboard WHERE guild_id = $1",
                guild_id
            )
        
        if not sounds:
            return None
        
        return random.choice(sounds)
    
    async def play_voice_troll(self, member: discord.Member, guild_id: int):
        if not member.voice or not member.voice.channel:
            return
        
        sound = await self.get_random_soundboard(guild_id)
        if not sound:
            logger.info(f"No soundboard files configured for guild {guild_id}")
            return
        
        if not os.path.exists(sound['file_path']):
            logger.error(f"Soundboard file not found: {sound['file_path']}")
            return
        
        voice_channel = member.voice.channel
        voice_client = None
        
        try:
            voice_client = await asyncio.wait_for(voice_channel.connect(), timeout=15.0)
            
            playback_done = asyncio.Event()
            
            def after_playback(error):
                if error:
                    logger.error(f"Playback error: {error}")
                self.bot.loop.call_soon_threadsafe(playback_done.set)
            
            audio_source = discord.FFmpegPCMAudio(sound['file_path'])
            voice_client.play(audio_source, after=after_playback)
            
            try:
                await asyncio.wait_for(playback_done.wait(), timeout=30.0)
                logger.info(f"Played troll sound '{sound['name']}' in {voice_channel.name}")
            except asyncio.TimeoutError:
                logger.error(f"Troll sound playback timed out after 30 seconds")
                voice_client.stop()
        except asyncio.TimeoutError:
            logger.warning(f"Voice connection timeout - voice features require proper UDP networking (not available on Replit)")
        except Exception as e:
            logger.error(f"Error playing voice troll: {e}")
        finally:
            if voice_client and voice_client.is_connected():
                try:
                    await voice_client.disconnect()
                except Exception as e:
                    logger.error(f"Error disconnecting voice client: {e}")
    
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return
        
        if not message.guild:
            return
        
        if message.channel.is_nsfw():
            return
        
        troll_config = await self.get_troll_config(message.guild.id)
        if not troll_config or not troll_config['enabled']:
            return
        
        keywords = troll_config['keywords'] or []
        message_lower = message.content.lower()
        
        if any(keyword.lower() in message_lower for keyword in keywords):
            if await self.is_on_cooldown(message.guild.id):
                return
            
            troll_response = await self.generate_troll_response(message.content)
            await message.channel.send(troll_response)
            
            if message.author.voice and message.author.voice.channel:
                await self.play_voice_troll(message.author, message.guild.id)
            
            await self.update_last_troll_time(message.guild.id)
    
    @commands.command(name='enabletrollmode')
    async def enable_troll_mode(self, ctx: commands.Context):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        await self.ensure_troll_config(ctx.guild.id)
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE troll_config SET enabled = TRUE WHERE guild_id = $1",
                ctx.guild.id
            )
        
        await ctx.send("✅ Troll mode enabled! 🤡")
    
    @commands.command(name='disabletrollmode')
    async def disable_troll_mode(self, ctx: commands.Context):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE troll_config SET enabled = FALSE WHERE guild_id = $1",
                ctx.guild.id
            )
        
        await ctx.send("✅ Troll mode disabled.")
    
    @commands.command(name='trollcooldown')
    async def set_troll_cooldown(self, ctx: commands.Context, minutes: int):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        if minutes < 1:
            await ctx.send("❌ Cooldown must be at least 1 minute.")
            return
        
        await self.ensure_troll_config(ctx.guild.id)
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE troll_config SET cooldown_minutes = $1 WHERE guild_id = $2",
                minutes, ctx.guild.id
            )
        
        await ctx.send(f"✅ Troll cooldown set to {minutes} minutes.")
    
    @commands.command(name='addtrollkeyword')
    async def add_troll_keyword(self, ctx: commands.Context, *, keyword: str):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        await self.ensure_troll_config(ctx.guild.id)
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE troll_config SET keywords = array_append(keywords, $1) WHERE guild_id = $2",
                keyword, ctx.guild.id
            )
        
        await ctx.send(f"✅ Added troll keyword: '{keyword}'")
    
    @commands.command(name='removetrollkeyword')
    async def remove_troll_keyword(self, ctx: commands.Context, *, keyword: str):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE troll_config SET keywords = array_remove(keywords, $1) WHERE guild_id = $2",
                keyword, ctx.guild.id
            )
        
        await ctx.send(f"✅ Removed troll keyword: '{keyword}'")
    
    @commands.command(name='trollkeywords')
    async def list_troll_keywords(self, ctx: commands.Context):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        troll_config = await self.get_troll_config(ctx.guild.id)
        
        if not troll_config or not troll_config['keywords']:
            await ctx.send("📋 No troll keywords configured yet. Use `!addtrollkeyword <word>` to add one.")
            return
        
        keywords_list = ", ".join(f"'{kw}'" for kw in troll_config['keywords'])
        await ctx.send(f"📋 **Troll Keywords:** {keywords_list}")
    
    @commands.command(name='trollsoundboardadd')
    async def add_troll_soundboard(self, ctx: commands.Context, name: str):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        if not ctx.message.attachments:
            await ctx.send("❌ Please attach an audio file (mp3, wav, ogg) to this command.")
            return
        
        attachment = ctx.message.attachments[0]
        
        allowed_extensions = ['.mp3', '.wav', '.ogg', '.m4a', '.flac']
        if not any(attachment.filename.lower().endswith(ext) for ext in allowed_extensions):
            await ctx.send(f"❌ Invalid file type. Allowed: {', '.join(allowed_extensions)}")
            return
        
        if attachment.size > 5 * 1024 * 1024:
            await ctx.send("❌ File too large. Maximum size is 5MB.")
            return
        
        file_extension = os.path.splitext(attachment.filename)[1]
        file_path = f"troll_sounds/{ctx.guild.id}_{name}{file_extension}"
        
        try:
            await attachment.save(file_path)
        except Exception as e:
            logger.error(f"Error saving soundboard file: {e}")
            await ctx.send("❌ Failed to save audio file.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            try:
                await conn.execute(
                    """INSERT INTO troll_soundboard (guild_id, name, file_path, file_size, added_by)
                       VALUES ($1, $2, $3, $4, $5)
                       ON CONFLICT (guild_id, name) DO UPDATE 
                       SET file_path = $3, file_size = $4, added_by = $5, added_at = NOW()""",
                    ctx.guild.id, name, file_path, attachment.size, ctx.author.id
                )
                await ctx.send(f"✅ Added soundboard sound: '{name}' 🔊")
            except Exception as e:
                logger.error(f"Error adding soundboard to database: {e}")
                await ctx.send("❌ Failed to add soundboard sound to database.")
    
    @commands.command(name='trollsoundboardremove')
    async def remove_troll_soundboard(self, ctx: commands.Context, name: str):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            sound = await conn.fetchrow(
                "SELECT file_path FROM troll_soundboard WHERE guild_id = $1 AND name = $2",
                ctx.guild.id, name
            )
            
            if not sound:
                await ctx.send(f"❌ Sound '{name}' not found.")
                return
            
            try:
                if os.path.exists(sound['file_path']):
                    os.remove(sound['file_path'])
            except Exception as e:
                logger.error(f"Error removing soundboard file: {e}")
            
            await conn.execute(
                "DELETE FROM troll_soundboard WHERE guild_id = $1 AND name = $2",
                ctx.guild.id, name
            )
            
            await ctx.send(f"✅ Removed soundboard sound: '{name}'")
    
    @commands.command(name='trollsoundboard')
    async def list_troll_soundboard(self, ctx: commands.Context):
        if not await self.is_staff(ctx):
            await ctx.send("❌ You don't have permission to use this command.")
            return
        
        pool = config.get_db_pool()
        if not pool:
            await ctx.send("❌ Database not available.")
            return
        
        async with pool.acquire() as conn:
            sounds = await conn.fetch(
                "SELECT name, file_size, added_at FROM troll_soundboard WHERE guild_id = $1 ORDER BY name",
                ctx.guild.id
            )
        
        if not sounds:
            await ctx.send("📋 No soundboard sounds configured yet. Use `!trollsoundboardadd <name>` with an audio file attachment.")
            return
        
        sound_list = "\n".join([
            f"• **{sound['name']}** ({sound['file_size'] / 1024:.1f} KB)"
            for sound in sounds
        ])
        
        await ctx.send(f"🔊 **Troll Soundboard:**\n{sound_list}")

async def setup(bot: commands.Bot):
    await bot.add_cog(TrollMode(bot))
