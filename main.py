import discord
from discord.ext import commands
import os

intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix='!', intents=intents)

@bot.event
async def on_ready():
    print(f'{bot.user} has connected to Discord!')
    print(f'Bot is in {len(bot.guilds)} server(s)')

@bot.event
async def on_member_join(member):
    guild = member.guild
    
    welcome_message = f"Welcome to {guild.name}, {member.mention}! 🎉\n\nWe're glad to have you here!"
    
    if guild.system_channel is not None:
        try:
            await guild.system_channel.send(welcome_message)
        except (discord.Forbidden, discord.HTTPException) as e:
            print(f"Could not send welcome message to system channel: {e}")
            try:
                await member.send(f"Welcome to {guild.name}! 🎉\n\nWe're glad to have you here!")
            except (discord.Forbidden, discord.HTTPException) as e:
                print(f"Could not send DM to {member.name}: {e}")
    else:
        try:
            await member.send(f"Welcome to {guild.name}! 🎉\n\nWe're glad to have you here!")
        except (discord.Forbidden, discord.HTTPException) as e:
            print(f"Could not send welcome message to {member.name}: {e}")

if __name__ == "__main__":
    token = os.getenv('DISCORD_BOT_TOKEN')
    if token is None:
        print("Error: DISCORD_BOT_TOKEN environment variable not set")
        print("Please set your Discord bot token in the Secrets tab")
    else:
        bot.run(token)
