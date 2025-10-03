import discord
from discord.ext import commands
import os
import logging
import random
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
                        {"role": "system", "content": "You are a witty, comedic Discord troll. Respond with a funny, slightly sarcastic comeback or joke. Keep it under 100 characters and PG-13."},
                        {"role": "user", "content": message_content}
                    ],
                    max_tokens=50,
                    temperature=0.9
                )
                return response.choices[0].message.content
            except Exception as e:
                logger.error(f"Error generating ChatGPT response: {e}")
                return random.choice(CANNED_RESPONSES)
        else:
            return random.choice(CANNED_RESPONSES)
    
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

async def setup(bot: commands.Bot):
    await bot.add_cog(TrollMode(bot))
