"""The /osrs commands: link your Old School RuneScape accounts, see who plays what, and set up drop flexing.

Design and the why behind it: docs/osrs-design.md. The pieces live in osrs/ (name rules, Wise Old Man,
webhooks, buttons, the VJ's lines); this file is the thin layer that turns slash commands into calls to them.
"""

import logging
from typing import Optional

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from core.accounts_view import AccountChoice, AccountsView
from core.database import OsrsAccount, OsrsSettings
from osrs import flexing, lines, wom
from osrs.accounts import clean_rsn, rsn_key
from osrs.ui import RegisterFlow

EMBED_COLOUR = discord.Colour.from_str("#B0B57B")  # the same olive as the Dink embeds (swannobi's embedColor)
MENTIONS_PER_MESSAGE = 50  # a ping message must stay under Discord's 2,000 characters; a mention is ~22


# GroupCog turns every command in this class into a subcommand: register becomes "/osrs register".
# guild_only: these commands only make sense in a server (DMs have no flexing channel or members to look up).
@app_commands.guild_only()
# Every command is a method here, and so is every helper the buttons and /setup call: many on purpose
# pylint: disable-next=too-many-public-methods
class Osrs(commands.GroupCog, group_name="osrs", group_description="Link your OSRS accounts and flex your drops."):
    """Old School RuneScape: account linking and drop flexing"""

    def __init__(self, bot):
        logging.info("OSRS cog initialized.")
        self.bot = bot
        self.session: Optional[aiohttp.ClientSession] = None
        self.settings_checked = False
        # Each server's OSRS settings (osrs_settings), kept in memory so the buttons can look them up right away
        self.settings: dict[int, OsrsSettings] = {}

    async def cog_load(self):
        # One web session for the cog's whole life (for Wise Old Man), closed again on shutdown
        self.session = aiohttp.ClientSession()
        self.settings = {row.guild_id: row for row in await self.bot.db.get_all_osrs_settings()}

    async def cog_unload(self):
        if self.session:
            await self.session.close()

    @commands.Cog.listener()
    async def on_ready(self):
        # on_ready runs again after every reconnect; once per start is enough
        if not self.settings_checked:
            self.settings_checked = True
            await self.import_env_settings()
            self.log_settings()
            pairs = [self.channels(guild_id) for guild_id in self.settings]
            await flexing.add_missing_avatars(self.bot, [(main, deaths) for main, deaths in pairs if main])

    async def import_env_settings(self) -> None:
        """Until 2026-12 the one flexing server came from .env (OSRS_FLEXING_CHANNEL_ID, OSRS_DEATHS_CHANNEL_ID), with
        the Ugandans clan. Copies that in as its server's /setup osrs settings, once (never over settings made with
        /setup osrs). After that the .env lines can go. Needs the bot connected, to know which server the channel's in."""
        main = flexing.text_channel(self.bot, flexing.channel_id_from_env("OSRS_FLEXING_CHANNEL_ID"))
        if main is None:
            return
        deaths = flexing.text_channel(self.bot, flexing.channel_id_from_env("OSRS_DEATHS_CHANNEL_ID"))
        settings = OsrsSettings(
            main.guild.id,
            main.id,
            deaths.id if deaths and deaths.guild.id == main.guild.id else None,
            wom.FIRST_CLAN_GROUP_ID,
            wom.FIRST_CLAN_NAME,
        )
        if await self.bot.db.import_first_osrs_server(settings):
            self.settings[settings.guild_id] = settings
            logging.info(
                "OSRS: copied the .env flexing setup into '%s'. OSRS_FLEXING_CHANNEL_ID and OSRS_DEATHS_CHANNEL_ID "
                "can come out of .env now; /setup osrs changes it.",
                main.guild.name,
            )

    def log_settings(self) -> None:
        """Says in the log where flexing is on, and warns about channels the bot can't see. Settings that don't work
        only switch that part off: the bot must always start (the production host rolls back one that doesn't)."""
        working = 0
        for guild_id, row in self.settings.items():
            main, deaths = self.channels(guild_id)
            if row.flexing_channel_id and main is None:
                logging.warning(
                    "OSRS flexing in server %s: its channel is gone or hidden, so flexing is off.", guild_id
                )
            if row.deaths_channel_id and deaths is None:
                logging.warning("OSRS flexing in server %s: its deaths channel is gone or hidden.", guild_id)
            working += main is not None
        logging.info("OSRS: drop flexing is on in %d server(s). /setup osrs flexing sets it up.", working)

    # ---- helpers (also used by the buttons in osrs/ui.py)

    def clan_group(self, guild_id: int) -> Optional[int]:
        """This server's clan (its Wise Old Man group), or None if it has none."""
        row = self.settings.get(guild_id)
        return row.clan_group_id if row else None

    def clan_name(self, guild_id: int) -> str:
        row = self.settings.get(guild_id)
        return (row.clan_name if row else None) or lines.CLAN_NAME

    async def clan_keys(self, guild_id: int) -> Optional[frozenset[str]]:
        """Who's in this server's clan, per Wise Old Man; None if it has no clan or WOM can't be reached."""
        group = self.clan_group(guild_id)
        clan = await wom.fetch_clan(self.session, group) if group else None
        return clan.member_keys if clan else None

    @staticmethod
    def in_clan(account: OsrsAccount, group: Optional[int], clan: Optional[frozenset[str]]) -> bool:
        """Is this account in the server's clan (group)? Yes if Wise Old Man says so, or if they told us so. What
        people told us (clan_answer) is about the first clan, the Ugandans: the question was only ever about them,
        so it counts there and nowhere else."""
        if group is None:
            return False
        said_so = account.clan_answer == "member" and group == wom.FIRST_CLAN_GROUP_ID
        return said_so or (clan is not None and account.rsn_key in clan)

    @staticmethod
    def asks_clan_question(group: Optional[int]) -> bool:
        """The "joining the clan?" question is asked for the first clan only, since the answer is stored without
        saying which clan it's about. Other clans get the 🏰 from Wise Old Man alone."""
        return group == wom.FIRST_CLAN_GROUP_ID

    def channels(self, guild_id: int) -> tuple[Optional[discord.TextChannel], Optional[discord.TextChannel]]:
        """(flexing channel, deaths channel) in this server; either is None when it isn't set up (or can't be seen).
        No flexing channel means no deaths channel either: deaths are part of the flexing kit."""
        row = self.settings.get(guild_id)
        main = flexing.text_channel(self.bot, row.flexing_channel_id) if row else None
        if main is None:
            return None, None
        return main, flexing.text_channel(self.bot, row.deaths_channel_id)

    def flexing_channel_mention(self, guild_id: int) -> str:
        main, _ = self.channels(guild_id)
        return main.mention if main else "the flexing channel"

    def deaths_channel_mention(self, guild_id: int) -> str:
        _, deaths = self.channels(guild_id)
        return deaths.mention if deaths else "the deaths channel"

    async def flexing_steps(self, guild_id: int, user_id: int) -> list[str]:
        """The flexing questions to ask this person here: none if flexing isn't set up or they have the kit already."""
        main, deaths = self.channels(guild_id)
        if main is None or await self.bot.db.is_guild_flexer(guild_id, user_id):
            return []
        return ["flexing", "deaths"] if deaths else ["flexing"]

    async def flexing_kit_for(self, guild_id: int, user_id: int, deaths: bool) -> str:
        """This server's flexing kit text (and remember them as a flexer), or a message saying what's missing.
        deaths: whether they want their deaths posted in the deaths channel."""
        main, deaths_channel = self.channels(guild_id)
        if main is None:
            return lines.FLEX_NOT_SET_UP
        try:
            kit = await flexing.make_kit(self.bot, main, deaths_channel, deaths)
        except discord.Forbidden:
            return lines.FLEX_NO_PERMISSION.format(channel=main.mention)
        await self.bot.db.add_guild_flexer(guild_id, user_id)
        return kit

    async def accounts_embed(
        self, guild_id: int, member: discord.abc.User, accounts: list[OsrsAccount]
    ) -> discord.Embed:
        group = self.clan_group(guild_id)
        clan = await self.clan_keys(guild_id)
        rows = []
        for account in accounts:
            marks = (" ⭐" if account.is_default else "") + (" 🏰" if self.in_clan(account, group, clan) else "")
            rows.append(f"**{discord.utils.escape_markdown(account.rsn)}**{marks}")
        embed = discord.Embed(
            title=f"{member.display_name}'s OSRS accounts", description="\n".join(rows), colour=EMBED_COLOUR
        )
        embed.set_footer(text=lines.ACCOUNTS_LEGEND if group else lines.ACCOUNTS_LEGEND_NO_CLAN)
        return embed

    # ---- commands

    @app_commands.command(name="register", description="Link an OSRS account to your Discord (alts welcome)")
    @app_commands.describe(rsn="The account's in-game name")
    async def register(self, interaction: discord.Interaction, rsn: str) -> None:
        name = clean_rsn(rsn)
        if name is None:
            await interaction.response.send_message(
                lines.INVALID_RSN.format(rsn=discord.utils.escape_markdown(rsn)), ephemeral=True
            )
            return

        key = rsn_key(name)
        shown = discord.utils.escape_markdown(name)  # so "Iron_Morph_" doesn't turn into italics
        owner = await self.bot.db.add_osrs_account(interaction.user.id, name, key)
        if owner == interaction.user.id:
            await interaction.response.send_message(lines.ALREADY_YOURS.format(rsn=shown), ephemeral=True)
            return
        if owner is not None:
            # <@id> shows as their name; it doesn't ping anyone because the message is ephemeral
            await interaction.response.send_message(lines.TAKEN.format(rsn=shown, owner=f"<@{owner}>"), ephemeral=True)
            return

        # Asking Wise Old Man can take a second, and Discord wants an answer within 3: defer first
        await interaction.response.defer(ephemeral=True)
        accounts = await self.bot.db.get_osrs_accounts(interaction.user.id)
        this_one = next(account for account in accounts if account.rsn_key == key)
        intro = lines.REGISTERED.format(rsn=shown) + (lines.REGISTERED_DEFAULT if this_one.is_default else "")

        # The questions, in order: flexing → deaths → clan. Each is skipped when it doesn't apply.
        guild_id = interaction.guild_id
        steps = await self.flexing_steps(guild_id, interaction.user.id)
        group = self.clan_group(guild_id)
        if self.asks_clan_question(group):
            clan = await self.clan_keys(guild_id)
            if not any(self.in_clan(account, group, clan) for account in accounts):  # one clan account = never again
                steps.append("clan")

        flow = RegisterFlow(self, interaction, steps, name=name, intro=intro)
        if flow.next_step():
            await interaction.edit_original_response(content=flow.text(), view=flow)
        else:
            await interaction.edit_original_response(content=intro)

    @app_commands.command(name="accounts", description="Your linked OSRS accounts: pick your main, or unlink one")
    async def accounts(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        await interaction.edit_original_response(**await self.accounts_reply(interaction.guild_id, interaction.user))

    async def accounts_reply(self, guild_id: int, user: discord.abc.User, said: str = "") -> dict:
        """The /osrs accounts message (what's said first, if anything, then the list with its dropdowns), as the
        arguments for sending or editing it. With no accounts left, just the "none yet" line."""
        accounts = await self.bot.db.get_osrs_accounts(user.id)
        if not accounts:
            return {"content": f"{said}\n{lines.NO_ACCOUNTS}".strip(), "embed": None, "view": None}
        choices = [AccountChoice(account.rsn_key, account.rsn, account.is_default) for account in accounts]
        view = AccountsView(choices, self.picked_main, self.picked_unlink)
        return {"content": said or None, "embed": await self.accounts_embed(guild_id, user, accounts), "view": view}

    async def picked_main(self, interaction: discord.Interaction, key: str) -> None:
        """Someone picked "make this my main" under /osrs accounts (what /osrs default used to do)."""
        rsn = await self.picked_name(interaction.user.id, key)
        if await self.bot.db.set_default_osrs_account(interaction.user.id, key):
            said = lines.NEW_DEFAULT.format(rsn=discord.utils.escape_markdown(rsn))
        else:
            said = lines.NOT_YOURS.format(rsn=discord.utils.escape_markdown(rsn))
        await interaction.response.edit_message(
            **await self.accounts_reply(interaction.guild_id, interaction.user, said)
        )

    async def picked_unlink(self, interaction: discord.Interaction, key: str) -> None:
        """Someone picked "unlink this one" under /osrs accounts (what /osrs remove used to do)."""
        rsn = await self.picked_name(interaction.user.id, key)
        if await self.bot.db.remove_osrs_account(interaction.user.id, key):
            said = lines.REMOVED.format(rsn=discord.utils.escape_markdown(rsn))
        else:
            said = lines.NOT_YOURS.format(rsn=discord.utils.escape_markdown(rsn))
        await interaction.response.edit_message(
            **await self.accounts_reply(interaction.guild_id, interaction.user, said)
        )

    async def picked_name(self, user_id: int, key: str) -> str:
        """The account's name as they typed it, for the reply (the dropdown hands us its key)."""
        accounts = await self.bot.db.get_osrs_accounts(user_id)
        return next((account.rsn for account in accounts if account.rsn_key == key), key)

    @app_commands.command(name="whois", description="Shows which OSRS accounts a server member plays")
    @app_commands.describe(member="The person to look up")
    async def whois(self, interaction: discord.Interaction, member: discord.Member) -> None:
        await interaction.response.defer()  # public: whois is a conversation piece
        accounts = await self.bot.db.get_osrs_accounts(member.id)
        if not accounts:
            await interaction.edit_original_response(
                content=lines.WHOIS_NOBODY.format(member=member.mention),
                allowed_mentions=discord.AllowedMentions.none(),  # show the name, but don't ping them
            )
            return
        await interaction.edit_original_response(
            embed=await self.accounts_embed(interaction.guild_id, member, accounts)
        )

    @app_commands.command(name="flexing", description="Get what to paste into Dink to flex your drops")
    async def flexing(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)  # only you see it: the webhook link is a secret
        _, deaths = self.channels(interaction.guild_id)
        if deaths is None:  # no deaths channel (or flexing not set up): nothing to ask, straight to the kit
            kit = await self.flexing_kit_for(interaction.guild_id, interaction.user.id, False)
            await interaction.edit_original_response(content=kit)
            return
        # Ask the deaths question first, so the kit matches the answer
        flow = RegisterFlow(self, interaction, steps=["deaths"])
        flow.next_step()
        await interaction.edit_original_response(content=flow.text(), view=flow)

    # ---- the VIP side, run from /setup osrs ... and /setup osrs-webhook (cogs/server_setup.py has the commands)

    async def setup_summary(self, guild: discord.Guild) -> str:
        """Where flexing goes and which clan, for /setup show."""
        row = self.settings.get(guild.id)
        main, deaths = self.channels(guild.id)
        if main:
            text = f"Flexing: {main.mention}" + (f", deaths in {deaths.mention}" if deaths else "")
        elif row and row.flexing_channel_id:
            text = "⚠️ Flexing: its channel is gone or the bot can't see it. `/setup osrs flexing` picks another."
        else:
            text = "Flexing: off. `/setup osrs flexing` switches it on."
        group = self.clan_group(guild.id)
        text += f"\nClan: {self.clan_name(guild.id)} (Wise Old Man group {group})" if group else "\nClan: none"
        return text

    async def save(self, guild_id: int, **changes) -> OsrsSettings:
        """Changes some of this server's settings, keeping the rest, and saves them."""
        current = self.settings.get(guild_id) or OsrsSettings(guild_id, None, None, None, None)
        new = current._replace(**changes)
        await self.bot.db.save_osrs_settings(new)
        self.settings[guild_id] = new
        return new

    async def set_flexing(
        self,
        interaction: discord.Interaction,
        channel: Optional[discord.TextChannel],
        deaths: Optional[discord.TextChannel],
    ) -> None:
        """/setup osrs flexing [channel] [deaths]: where drops (and, if people want, deaths) go. No channel = off."""
        guild = interaction.guild
        before, _ = self.channels(guild.id)
        await self.save(
            guild.id,
            flexing_channel_id=channel.id if channel else None,
            deaths_channel_id=deaths.id if deaths else None,
        )
        logging.info("OSRS flexing in '%s' set to %s / %s by %s", guild.name, channel, deaths, interaction.user.id)
        if channel is None:
            await interaction.response.send_message(lines.SETUP_FLEX_OFF, ephemeral=True)
            return
        text = [lines.SETUP_FLEX_ON.format(channel=channel.mention)]
        if deaths:
            text.append(lines.SETUP_DEATHS_ON.format(channel=deaths.mention))
        for place in (channel, deaths):
            if place and not place.permissions_for(guild.me).manage_webhooks:
                text.append(lines.SETUP_NEEDS_WEBHOOKS.format(channel=place.mention))
        if before is not None and before.id != channel.id:
            text.append(lines.SETUP_FLEX_MOVED.format(old=before.mention))
        await interaction.response.send_message("\n".join(text), ephemeral=True)

    async def set_clan(self, interaction: discord.Interaction, group: Optional[int]) -> None:
        """/setup osrs clan [group]: the server's clan, by its Wise Old Man group number. No group = no clan."""
        if group is None:
            await self.save(interaction.guild_id, clan_group_id=None, clan_name=None)
            await interaction.response.send_message(lines.SETUP_CLAN_OFF, ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)  # asking Wise Old Man can take a moment
        clan = await wom.fetch_clan(self.session, group)
        if clan is None:
            await interaction.edit_original_response(content=lines.SETUP_CLAN_NOT_FOUND.format(group=group))
            return
        await self.save(interaction.guild_id, clan_group_id=group, clan_name=clan.name)
        logging.info("OSRS clan in '%s' set to WOM group %s by %s", interaction.guild.name, group, interaction.user.id)
        await interaction.edit_original_response(
            content=lines.SETUP_CLAN_ON.format(
                clan=discord.utils.escape_markdown(clan.name), count=len(clan.member_keys)
            )
        )

    async def rotate_webhook(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        main, deaths = self.channels(interaction.guild_id)
        if main is None:
            await interaction.edit_original_response(content=lines.FLEX_NOT_SET_UP)
            return
        try:
            await flexing.replace_webhook(main, self.bot.user)
            if deaths:
                await flexing.replace_webhook(deaths, self.bot.user, flexing.DEATHS_WEBHOOK_NAME)
        except discord.Forbidden:
            await interaction.edit_original_response(content=lines.FLEX_NO_PERMISSION.format(channel=main.mention))
            return
        logging.warning(
            "Flexing webhook in '%s' replaced by %s (ID: %s)",
            interaction.guild.name,
            interaction.user.name,
            interaction.user.id,
        )

        # Let everyone who had the old link know, a batch of mentions per message
        flexers = await self.bot.db.get_guild_flexers(interaction.guild_id)
        for start in range(0, len(flexers), MENTIONS_PER_MESSAGE):
            mentions = " ".join(f"<@{user_id}>" for user_id in flexers[start : start + MENTIONS_PER_MESSAGE])
            await main.send(lines.ROTATED_PING.format(mentions=mentions))
        await interaction.edit_original_response(
            content=lines.ROTATED_DONE.format(count=len(flexers), channel=main.mention)
        )


async def setup(bot):
    await bot.add_cog(Osrs(bot))
