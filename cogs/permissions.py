import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext.commands import Cog

from core.custom_exceptions import ExecutingUserNotVIPError


def is_server_vip(db, user: discord.abc.User, guild: Optional[discord.Guild]) -> bool:
    """Is this person a VIP here? Three ways to be one (2026-12, now that the bot lives in several servers):
    - a bot-wide VIP (Morgan and the crew, the owner included): VIP in every server;
    - a server VIP: made one with /setup people vip in this server;
    - anyone who can Manage Server here: they run the server anyway, so a new server works without Morgan.
    In DMs (guild None) only bot-wide VIPs count."""
    if user.id in db.vips:
        return True
    if guild is None:
        return False
    if user.id in db.guild_vips.get(guild.id, ()):
        return True
    permissions = getattr(user, "guild_permissions", None)  # only a Member (someone in this server) has these
    return bool(permissions and permissions.manage_guild)


def is_vip():
    async def predicate(interaction: discord.Interaction) -> bool:
        if is_server_vip(interaction.client.db, interaction.user, interaction.guild):
            return True
        raise ExecutingUserNotVIPError(interaction.user)

    # A name tag on the check, so the bot can tell VIP-only commands apart (see is_vip_command below)
    predicate.vip_only = True
    return app_commands.check(predicate)


def is_vip_command(command) -> bool:
    """True if the command has @is_vip() on it (tests/test_setup.py uses it to check /setup is VIP-only throughout).

    app_commands.check keeps every check of a command in command.checks, so we look for the one with our name tag.
    (A group, like /ladder, has no checks of its own: its subcommands do. getattr's [] covers that.)
    """
    return any(getattr(check, "vip_only", False) for check in getattr(command, "checks", []))


def format_user_list(user_ids, empty_text: str) -> str:
    """Turns user IDs into a newline-separated list of mentions that fits in an embed description.

    A mention is just the text <@id>: Discord displays it as the user's name, so we don't need an API
    call per user (fetch_user is slow, rate-limited, and raises an error for deleted accounts).
    """
    if not user_ids:
        return empty_text
    lines = [f"<@{user_id}>" for user_id in sorted(user_ids)]
    shown, length = [], 0
    for line in lines:
        if length + len(line) + 1 > 4000:  # embed descriptions max out at 4096 characters
            break
        shown.append(line)
        length += len(line) + 1  # +1 for the newline
    hidden = len(lines) - len(shown)
    return "\n".join(shown) + (f"\n...and {hidden} more" if hidden else "")


class Permissions(Cog, name="Permissions"):
    """**A cog that provides permission-related commands**"""

    def __init__(self, bot):
        logging.info("Permissions cog initialized.")
        self.bot = bot

    # Since 2026-11-16 these run from /setup people (cogs/server_setup.py), hidden from the / menu with the other
    # server setup. The work still happens here.

    # Who can do what (2026-12): bot-wide VIPs and bans (user_roles) count in every server, and only a bot-wide VIP can
    # give or take them (everywhere=True). Everyone else who can run /setup works on this server's list only.

    async def refuse_everywhere(self, interaction: discord.Interaction, everywhere: bool) -> bool:
        """everywhere=True is for bot-wide VIPs only. Replies and returns True if this caller can't use it."""
        if everywhere and interaction.user.id not in self.bot.db.vips:
            await interaction.followup.send(
                "Only a bot-wide VIP can do that everywhere. Leave `everywhere` off to do it in this server."
            )
            return True
        return False

    def status_here(self, user: discord.abc.User, guild: discord.Guild) -> str:
        """What someone is in this server, in words."""
        db = self.bot.db
        if user.id in db.banned:
            return "BANNED everywhere"
        if user.id in db.guild_banned.get(guild.id, ()):
            return "BANNED in this server"
        if user.id in db.vips:
            return "VIP everywhere"
        if user.id in db.guild_vips.get(guild.id, ()):
            return "VIP in this server"
        if is_server_vip(db, user, guild):
            return "VIP in this server (they can Manage Server)"
        return "No special permissions"

    async def check_permissions(self, interaction: discord.Interaction, user: discord.User) -> None:
        """
        **Replies to the executing user with the permissions of the user provided**

        Usage Example: `/setup people check @SomeUser`
        """

        await interaction.response.defer()
        status = self.status_here(user, interaction.guild)
        if status.startswith("BANNED"):
            color = discord.Colour.red()
        elif status.startswith("VIP"):
            color = discord.Colour.green()
        else:
            color = discord.Colour.orange()
        embed = discord.Embed(title=f"Permissions for: {user.name}", description=f"Status: {status}", color=color)
        await interaction.followup.send(embed=embed)

    async def send_list(
        self, interaction: discord.Interaction, title: str, here: set, everywhere: set, colour: discord.Colour
    ) -> None:
        """/setup people vips and banned: this server's list, then the bot-wide one (names only for bot-wide VIPs:
        other servers' admins just see how many)."""
        await interaction.response.defer()
        embed = discord.Embed(title=title, color=colour)
        embed.add_field(name="In this server", value=format_user_list(here, "Nobody.")[:1024], inline=False)
        if interaction.user.id in self.bot.db.vips:
            embed.add_field(name="Everywhere", value=format_user_list(everywhere, "Nobody.")[:1024], inline=False)
        else:
            embed.add_field(name="Everywhere", value=f"{len(everywhere)} people (set by the bot's owner)", inline=False)
        await interaction.followup.send(embed=embed)

    async def list_banned_users(self, interaction: discord.Interaction) -> None:
        """
        **Replies with everyone banned from the bot here and everywhere**

        Usage Example: `/setup people banned`
        """
        db = self.bot.db
        here = db.guild_banned.get(interaction.guild_id, set())
        await self.send_list(interaction, "BANNED Users", here, db.banned, discord.Colour.red())

    async def list_vip_users(self, interaction: discord.Interaction) -> None:
        """
        **Replies with every VIP here and everywhere** (anyone who can Manage Server is a VIP here too)

        Usage Example: `/setup people vips`
        """
        db = self.bot.db
        here = db.guild_vips.get(interaction.guild_id, set())
        await self.send_list(
            interaction, "VIP Users (plus anyone who can Manage Server)", here, db.vips, discord.Colour.green()
        )

    async def grant_ban_user(self, interaction: discord.Interaction, user: discord.User, everywhere: bool) -> None:
        """
        **Bans the user provided from the bot, in this server or (bot-wide VIPs only) everywhere**

        Usage Example: `/setup people ban @SomeUser`
        """

        await interaction.response.defer()
        db, guild = self.bot.db, interaction.guild
        if await self.refuse_everywhere(interaction, everywhere):
            return
        if user.id == db.owner_id:
            await interaction.followup.send("Cannot ban the bot owner.")
            return
        if db.is_banned(user.id, None if everywhere else guild.id):
            await interaction.followup.send(f"User {user.name} is already banned from the bot.")
            return
        # A VIP here can't be banned by someone who isn't bot-wide: otherwise a server VIP could ban the server's own
        # admins. Bot-wide VIPs can, since they're above every server's list.
        if interaction.user.id not in db.vips and is_server_vip(db, user, guild):
            await interaction.followup.send(
                f"User {user.name} is a VIP here. Take that away first (`/setup people reset`)."
            )
            return

        if everywhere:
            await db.set_user_role(user.id, 'BANNED')
            await interaction.followup.send(f"User {user.name} has been banned from the bot in every server.")
        else:
            await db.set_guild_user_role(guild.id, user.id, 'BANNED')
            await interaction.followup.send(f"User {user.name} has been banned from the bot in this server.")

    async def grant_vip_user(self, interaction: discord.Interaction, user: discord.User, everywhere: bool) -> None:
        """
        **Gives VIP status to the user provided, in this server or (bot-wide VIPs only) everywhere**

        Usage Example: `/setup people vip @SomeUser`
        """

        await interaction.response.defer()
        db, guild = self.bot.db, interaction.guild
        if await self.refuse_everywhere(interaction, everywhere):
            return
        if db.is_banned(user.id, guild.id):
            await interaction.followup.send(f"Cannot give user {user.name} VIP status, as they are BANNED.")
            return
        if user.id in db.vips or (not everywhere and user.id in db.guild_vips.get(guild.id, ())):
            await interaction.followup.send(f"User {user.name} already has VIP status.")
            return

        if everywhere:
            await db.set_user_role(user.id, 'VIP')
            await interaction.followup.send(f"User {user.name} has been granted VIP status in every server.")
        else:
            await db.set_guild_user_role(guild.id, user.id, 'VIP')
            await interaction.followup.send(
                f"User {user.name} has been granted VIP status in this server. "
                "(`/setup` only shows for people who can Manage Server; to show it to them, go to "
                "Server Settings → Integrations → VideoJoker.)"
            )

    async def reset_permissions(self, interaction: discord.Interaction, user: discord.User, everywhere: bool) -> None:
        """
        **Takes away the user's VIP or ban in this server, or (bot-wide VIPs only) everywhere too**

        Usage Example: `/setup people reset @SomeUser`
        """

        await interaction.response.defer()
        db, guild = self.bot.db, interaction.guild
        if await self.refuse_everywhere(interaction, everywhere):
            return
        await db.remove_guild_user_role(guild.id, user.id)
        if everywhere:
            await db.remove_user_role(user.id)
            await interaction.followup.send(f"Permissions for user {user.name} have been reset everywhere.")
            return
        text = f"Permissions for user {user.name} have been reset in this server."
        if user.id in db.vips or user.id in db.banned:
            text += " (They're still VIP or banned everywhere: only a bot-wide VIP can change that.)"
        await interaction.followup.send(text)


async def setup(bot):
    await bot.add_cog(Permissions(bot))
