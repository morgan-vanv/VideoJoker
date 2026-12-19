"""/bugreport: anyone tells Morgan when the VJ misbehaves, without leaving Discord.

/bugreport opens a short form (what went wrong, and optionally what you were doing). The report is saved in the
bug_reports table first, so nothing is lost even if posting it fails, and then posted as a card:
- in the server's bug report channel, if a VIP picked one with /setup bugreports, or
- otherwise in the bot owner's DMs (OWNER in .env).
From a DM with the bot, it always goes to the owner.

The card names the reporter inside the embed, so it never pings anyone. Each person can send one report a minute
(kept in memory: a restart resets it), which is plenty for real bugs and dull for spam. Banned users are already
stopped by the bot's global check.

Needs, in the report channel: View Channel, Send Messages, Embed Links (all in the bot's server-wide set).
"""

import logging
import math
import os
import time
from datetime import timedelta
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from bug_reports import card, lines
from core.version import get_version

COOLDOWN_SECONDS = 60

# What the bot needs in the report channel: discord.py's name for each permission, then how Discord's UI says it
NEEDED = {"view_channel": "View Channel", "send_messages": "Send Messages", "embed_links": "Embed Links"}


def missing(channel: discord.abc.GuildChannel) -> list[str]:
    """Which of the NEEDED permissions the bot doesn't have in this channel, as Discord's UI names them."""
    have = channel.permissions_for(channel.guild.me)
    return [label for name, label in NEEDED.items() if not getattr(have, name)]


class BugReportForm(discord.ui.Modal, title=lines.FORM_TITLE):
    """The pop-up form. Discord shows it; on submit, the cog does the rest."""

    what = discord.ui.TextInput(
        label=lines.WHAT_LABEL,
        placeholder=lines.WHAT_PLACEHOLDER,
        style=discord.TextStyle.paragraph,
        min_length=5,
        max_length=card.WHAT_MAX,
    )
    doing = discord.ui.TextInput(
        label=lines.DOING_LABEL,
        placeholder=lines.DOING_PLACEHOLDER,
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=card.DOING_MAX,
    )

    def __init__(self, cog: "BugReports"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction: discord.Interaction) -> None:  # pylint: disable=arguments-differ
        await self.cog.file_report(interaction, self.what.value.strip(), (self.doing.value or "").strip())


class BugReports(commands.Cog, name="BugReports"):
    """/bugreport, and where reports go (/setup bugreports has the command; the work happens here)"""

    def __init__(self, bot):
        logging.info("BugReports cog initialized.")
        self.bot = bot
        self.channels: dict[int, int] = {}  # server id -> the channel reports are posted in
        self.last_report: dict[int, float] = {}  # user id -> monotonic time of their last report

    async def cog_load(self):
        self.channels = await self.bot.db.get_bug_report_channels()
        if not self.channels and not os.getenv("OWNER"):
            # Hosting contract: the bot still starts; reports are saved, just not passed on
            logging.warning("Bug reports: no report channel and no OWNER, so reports are only saved in the database.")
        else:
            logging.info("Bug reports: a channel in %d server(s), the owner's DMs elsewhere.", len(self.channels))

    # ---- /bugreport

    @app_commands.command(name="bugreport", description="Something broken? Tell Morgan about it.")
    async def bugreport(self, interaction: discord.Interaction) -> None:
        wait = self.cooldown_left(interaction.user.id)
        if wait:
            when = discord.utils.format_dt(discord.utils.utcnow() + timedelta(seconds=wait), "R")  # "in 40 seconds"
            await interaction.response.send_message(lines.TOO_SOON.format(when=when), ephemeral=True)
            return
        await interaction.response.send_modal(BugReportForm(self))

    def cooldown_left(self, user_id: int) -> int:
        """Seconds until this person can report again (0 = now)."""
        last = self.last_report.get(user_id)
        left = COOLDOWN_SECONDS - (time.monotonic() - last) if last is not None else 0
        return max(0, math.ceil(left))

    async def file_report(self, interaction: discord.Interaction, what: str, doing: str) -> None:
        """Saves the report, then passes it on, then thanks the reporter (privately)."""
        # Passing it on can take a few seconds (looking up the owner for a DM), and Discord wants an answer to the
        # form within 3: defer says "working on it", privately, and the thank-you follows.
        await interaction.response.defer(ephemeral=True, thinking=True)
        user, guild = interaction.user, interaction.guild
        created_at = int(time.time())
        try:
            number = await self.bot.db.add_bug_report(
                guild.id if guild else None, user.id, what, doing, get_version(), created_at
            )
        except Exception:  # pylint: disable=broad-exception-caught  # the database logged it; tell the user
            await interaction.followup.send(lines.FAILED, ephemeral=True)
            return
        self.last_report[user.id] = time.monotonic()
        where = f"#{interaction.channel.name} in {guild.name}" if guild and interaction.channel else None
        report = card.Report(number, what, doing, user.id, str(user), where, get_version(), created_at)
        logging.info("Bug report #%d filed (server %s).", number, guild.id if guild else "DM")

        passed_on = await self.post(guild, card.build(report))
        line = lines.THANKS if passed_on else lines.SAVED_ONLY
        await interaction.followup.send(line.format(number=number), ephemeral=True)

    async def post(self, guild: Optional[discord.Guild], embed: discord.Embed) -> bool:
        """Posts the card in the server's report channel, or DMs it to the owner. True if it got somewhere."""
        nobody = discord.AllowedMentions.none()
        channel = self.report_channel(guild) if guild else None
        if channel is not None:
            try:
                await channel.send(embed=embed, allowed_mentions=nobody)
                return True
            except discord.HTTPException as error:
                logging.warning("Bug reports: couldn't post in #%s (%s); trying the owner's DMs.", channel.name, error)
        owner_id = self.bot.db.owner_id
        if not owner_id:
            return False
        try:
            owner = self.bot.get_user(owner_id) or await self.bot.fetch_user(owner_id)
            await owner.send(embed=embed, allowed_mentions=nobody)
            return True
        except discord.HTTPException as error:
            logging.warning("Bug reports: couldn't DM the owner (%s). The report is saved.", error)
            return False

    def report_channel(self, guild: discord.Guild) -> Optional[discord.TextChannel]:
        """The server's report channel, if it has one and the bot can post there."""
        channel = guild.get_channel(self.channels.get(guild.id, 0))
        if not isinstance(channel, discord.TextChannel):
            return None
        return None if missing(channel) else channel

    # ---- the setting, run from /setup bugreports (cogs/server_setup.py has the command)

    async def setup_summary(self, guild: discord.Guild) -> str:
        """Where this server's bug reports go, for /setup show."""
        open_reports = await self.bot.db.count_open_bug_reports()
        channel_id = self.channels.get(guild.id)
        if not channel_id:
            where = "The owner's DMs. `/setup bugreports` with a channel posts them there instead."
        elif (channel := guild.get_channel(channel_id)) is None:
            where = "⚠️ The report channel is gone (deleted?), so they go to the owner's DMs. Run `/setup bugreports`."
        elif needs := missing(channel):
            where = f"{channel.mention}\n⚠️ Missing in {channel.mention}: {', '.join(needs)}"
        else:
            where = channel.mention
        return f"{where}\n{open_reports} open across every server."

    async def set_channel(self, interaction: discord.Interaction, channel: Optional[discord.TextChannel]) -> None:
        guild = interaction.guild
        if channel is None:
            await self.bot.db.clear_bug_report_channel(guild.id)
            self.channels.pop(guild.id, None)
            logging.info("Bug reports: '%s' back to the owner's DMs.", guild.name)
            await interaction.response.send_message(lines.OFF, ephemeral=True)
            return
        if needs := missing(channel):
            await interaction.response.send_message(
                lines.CANT_POST.format(channel=channel.mention, missing=", ".join(needs)), ephemeral=True
            )
            return
        await self.bot.db.set_bug_report_channel(guild.id, channel.id)
        self.channels[guild.id] = channel.id
        logging.info("Bug reports: '%s' posts them in #%s.", guild.name, channel.name)
        await interaction.response.send_message(lines.ON.format(channel=channel.mention), ephemeral=True)


async def setup(bot):
    await bot.add_cog(BugReports(bot))
