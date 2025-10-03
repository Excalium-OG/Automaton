"""
Discord bot main entry point.
Loads environment variables, creates database pool, registers cogs,
and optionally runs a keep-alive endpoint.
"""
import os
import sys
import asyncio
import logging
from aiohttp import web
import discord
from discord.ext import commands
import asyncpg
import config
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(name)s %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

# Bot setup
intents = discord.Intents.default()
intents.members = True
intents.messages = True
intents.message_content = True
intents.guilds = True

bot = commands.Bot(command_prefix='!', intents=intents)


async def init_db():
    """Initialize the database connection pool."""
    database_url = config.DATABASE_URL
    if not database_url:
        logger.error("DATABASE_URL environment variable not set")
        await bot.close()
        return False
    
    try:
        pool = await asyncpg.create_pool(database_url, min_size=2, max_size=10)
        config.set_db_pool(pool)
        logger.info("Database connection pool created")
        return True
    except Exception as e:
        logger.error(f"Failed to create database pool: {e}")
        await bot.close()
        return False


async def load_cogs():
    """Load all bot cogs."""
    cogs = [
        'cogs.moderation',
        'cogs.leveling',
        'cogs.invites',
        'cogs.admin',
        'cogs.youtube_notifs',
        'cogs.troll_mode',
        'cogs.scheduler',
    ]
    
    for cog in cogs:
        try:
            await bot.load_extension(cog)
            logger.info(f"Loaded cog: {cog}")
        except Exception as e:
            logger.error(f"Failed to load cog {cog}: {e}")


async def keep_alive_server():
    """Run a simple HTTP server for keep-alive pings."""
    async def health_check(request):
        return web.Response(text="Bot is running", status=200)
    
    app = web.Application()
    app.router.add_get('/', health_check)
    
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, '0.0.0.0', 8080)
    await site.start()
    logger.info("Keep-alive server started on port 8080")


@bot.event
async def on_ready():
    """Called when the bot is ready."""
    logger.info(f'{bot.user} has connected to Discord!')
    logger.info(f'Bot is in {len(bot.guilds)} server(s)')
    
    # Initialize database
    if not await init_db():
        logger.error("Failed to initialize database. Shutting down.")
        await bot.close()
        return
    
    # Load cogs
    await load_cogs()


@bot.event
async def on_command_error(ctx: commands.Context, error: Exception):
    """Global command error handler."""
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ You don't have permission to use this command.")
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(f"❌ Missing required argument: {error.param.name}")
    elif isinstance(error, commands.CommandNotFound):
        pass
    else:
        logger.error(f"Command error in {ctx.command}: {error}", exc_info=error)
        await ctx.send("❌ An error occurred while executing the command.")


async def shutdown():
    """Gracefully shutdown the bot and close database pool."""
    logger.info("Shutting down bot...")
    
    # Close database pool
    pool = config.get_db_pool()
    if pool:
        await pool.close()
        logger.info("Database pool closed")
    
    # Close bot
    await bot.close()


async def main():
    """Main entry point."""
    token = config.DISCORD_BOT_TOKEN
    if not token:
        logger.error("DISCORD_BOT_TOKEN environment variable not set")
        logger.error("Please set your Discord bot token in the environment")
        sys.exit(1)
    
    try:
        # Start keep-alive server if enabled
        if config.RUN_KEEPALIVE:
            asyncio.create_task(keep_alive_server())
        
        # Start the bot
        async with bot:
            await bot.start(token)
    except KeyboardInterrupt:
        logger.info("Received keyboard interrupt")
    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=e)
    finally:
        await shutdown()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bot stopped by user")
