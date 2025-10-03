import discord
from discord.ext import commands
import os
import asyncpg

intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix='!', intents=intents)
db_pool = None


async def init_db():
    global db_pool
    database_url = os.getenv('DATABASE_URL')
    if not database_url:
        print("Error: DATABASE_URL not found")
        await bot.close()
        return
    try:
        db_pool = await asyncpg.create_pool(database_url)
        print("Database connection pool created")
    except Exception as e:
        print(f"Error: Failed to create database pool: {e}")
        await bot.close()


async def is_staff_or_admin(ctx):
    if ctx.author.guild_permissions.administrator:
        return True

    async with db_pool.acquire() as conn:
        staff_roles = await conn.fetch(
            "SELECT role_id FROM staff_roles WHERE guild_id = $1",
            ctx.guild.id)

    staff_role_ids = [row['role_id'] for row in staff_roles]
    return any(role.id in staff_role_ids for role in ctx.author.roles)


async def ensure_guild_config(guild_id):
    async with db_pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO guild_config (guild_id, welcome_message_enabled) VALUES ($1, FALSE) ON CONFLICT DO NOTHING",
            guild_id)


@bot.event
async def on_ready():
    await init_db()
    print(f'{bot.user} has connected to Discord!')
    print(f'Bot is in {len(bot.guilds)} server(s)')


@bot.command(name='setstaffrole')
@commands.has_permissions(administrator=True)
async def set_staff_role(ctx, *, role_name: str):
    role = discord.utils.get(ctx.guild.roles, name=role_name)
    if not role:
        await ctx.send(f"❌ Role '{role_name}' not found.")
        return

    async with db_pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO staff_roles (guild_id, role_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id, role.id)

    await ctx.send(f"✅ '{role_name}' has been added as a staff role.")


@bot.command(name='removestaffrole')
@commands.has_permissions(administrator=True)
async def remove_staff_role(ctx, *, role_name: str):
    role = discord.utils.get(ctx.guild.roles, name=role_name)
    if not role:
        await ctx.send(f"❌ Role '{role_name}' not found.")
        return

    async with db_pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM staff_roles WHERE guild_id = $1 AND role_id = $2",
            ctx.guild.id, role.id)

    if result == "DELETE 0":
        await ctx.send(f"❌ '{role_name}' was not a staff role.")
    else:
        await ctx.send(f"✅ '{role_name}' has been removed as a staff role.")


@bot.command(name='setwelcomerole')
async def set_welcome_role(ctx, *, role_name: str):
    if not await is_staff_or_admin(ctx):
        await ctx.send("❌ You don't have permission to use this command.")
        return

    role = discord.utils.get(ctx.guild.roles, name=role_name)
    if not role:
        await ctx.send(f"❌ Role '{role_name}' not found.")
        return

    async with db_pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO welcome_roles (guild_id, role_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id, role.id)

    await ctx.send(f"✅ '{role_name}' will now be given to new members.")


@bot.command(name='removewelcomerole')
async def remove_welcome_role(ctx, *, role_name: str):
    if not await is_staff_or_admin(ctx):
        await ctx.send("❌ You don't have permission to use this command.")
        return

    role = discord.utils.get(ctx.guild.roles, name=role_name)
    if not role:
        await ctx.send(f"❌ Role '{role_name}' not found.")
        return

    async with db_pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM welcome_roles WHERE guild_id = $1 AND role_id = $2",
            ctx.guild.id, role.id)

    if result == "DELETE 0":
        await ctx.send(f"❌ '{role_name}' was not a welcome role.")
    else:
        await ctx.send(
            f"✅ '{role_name}' will no longer be given to new members.")


@bot.command(name='enablewelcome')
async def enable_welcome(ctx):
    if not await is_staff_or_admin(ctx):
        await ctx.send("❌ You don't have permission to use this command.")
        return

    await ensure_guild_config(ctx.guild.id)

    async with db_pool.acquire() as conn:
        await conn.execute(
            "UPDATE guild_config SET welcome_message_enabled = TRUE WHERE guild_id = $1",
            ctx.guild.id)

    await ctx.send("✅ Welcome messages have been enabled.")


@bot.command(name='disablewelcome')
async def disable_welcome(ctx):
    if not await is_staff_or_admin(ctx):
        await ctx.send("❌ You don't have permission to use this command.")
        return

    await ensure_guild_config(ctx.guild.id)

    async with db_pool.acquire() as conn:
        await conn.execute(
            "UPDATE guild_config SET welcome_message_enabled = FALSE WHERE guild_id = $1",
            ctx.guild.id)

    await ctx.send("✅ Welcome messages have been disabled.")


@bot.command(name='setwelcomechannel')
async def set_welcome_channel(ctx, channel_id: str):
    if not await is_staff_or_admin(ctx):
        await ctx.send("❌ You don't have permission to use this command.")
        return

    try:
        channel_id_int = int(channel_id)
    except ValueError:
        await ctx.send(
            "❌ Invalid channel ID. Please provide a valid channel ID number.")
        return

    channel = ctx.guild.get_channel(channel_id_int)
    if not channel:
        await ctx.send(
            f"❌ Channel with ID {channel_id} not found in this server.")
        return

    await ensure_guild_config(ctx.guild.id)

    async with db_pool.acquire() as conn:
        await conn.execute(
            "UPDATE guild_config SET welcome_channel_id = $1 WHERE guild_id = $2",
            channel_id_int, ctx.guild.id)

    await ctx.send(f"✅ Welcome messages will now be sent to {channel.mention}."
                   )


@bot.event
async def on_member_join(member):
    guild = member.guild
    await ensure_guild_config(guild.id)

    async with db_pool.acquire() as conn:
        welcome_roles = await conn.fetch(
            "SELECT role_id FROM welcome_roles WHERE guild_id = $1", guild.id)

        config = await conn.fetchrow(
            "SELECT welcome_message_enabled, welcome_channel_id FROM guild_config WHERE guild_id = $1",
            guild.id)

    for role_row in welcome_roles:
        role = guild.get_role(role_row['role_id'])
        if role:
            try:
                await member.add_roles(role)
                print(f"Assigned '{role.name}' role to {member.name}")
            except (discord.Forbidden, discord.HTTPException) as e:
                print(
                    f"Could not assign '{role.name}' role to {member.name}: {e}"
                )
        else:
            print(f"Role ID {role_row['role_id']} not found in {guild.name}")

    if config and config['welcome_message_enabled']:
        welcome_message = f"Welcome to {guild.name}, {member.mention}! 🎉\n\nWe're glad to have you here!"

        welcome_channel = None
        if config['welcome_channel_id']:
            welcome_channel = guild.get_channel(config['welcome_channel_id'])

        if welcome_channel:
            try:
                await welcome_channel.send(welcome_message)
            except (discord.Forbidden, discord.HTTPException) as e:
                print(
                    f"Could not send welcome message to configured channel: {e}"
                )
                try:
                    await member.send(
                        f"Welcome to {guild.name}! 🎉\n\nWe're glad to have you here!"
                    )
                except (discord.Forbidden, discord.HTTPException) as e:
                    print(f"Could not send DM to {member.name}: {e}")
        elif guild.system_channel is not None:
            try:
                await guild.system_channel.send(welcome_message)
            except (discord.Forbidden, discord.HTTPException) as e:
                print(f"Could not send welcome message to system channel: {e}")
                try:
                    await member.send(
                        f"Welcome to {guild.name}! 🎉\n\nWe're glad to have you here!"
                    )
                except (discord.Forbidden, discord.HTTPException) as e:
                    print(f"Could not send DM to {member.name}: {e}")
        else:
            try:
                await member.send(
                    f"Welcome to {guild.name}! 🎉\n\nWe're glad to have you here!"
                )
            except (discord.Forbidden, discord.HTTPException) as e:
                print(f"Could not send welcome message to {member.name}: {e}")


@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ You don't have permission to use this command.")
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(f"❌ Missing required argument: {error.param.name}")
    else:
        print(f"Command error: {error}")


if __name__ == "__main__":
    token = os.getenv('DISCORD_BOT_TOKEN')
    if token is None:
        print("Error: DISCORD_BOT_TOKEN environment variable not set")
        print("Please set your Discord bot token in the Secrets tab")
    else:
        bot.run(token)


