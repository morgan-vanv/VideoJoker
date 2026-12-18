"""The card a bug report becomes, wherever it's posted (a channel, or the owner's DMs)."""

from datetime import datetime, timezone
from typing import NamedTuple, Optional

import discord

from bug_reports import lines

COLOUR = discord.Colour.orange()
WHAT_MAX = 1000  # characters; the form's limits, also what fits comfortably in an embed
DOING_MAX = 300


class Report(NamedTuple):
    """One bug report, as the card shows it."""

    number: int
    what: str
    doing: str
    reporter_id: int
    reporter_name: str
    where: Optional[str]  # "#channel in Server", or None for a DM
    version: str
    created_at: int  # unix seconds


def build(report: Report) -> discord.Embed:
    """The card. The reporter is named inside the embed, so posting it never pings anyone."""
    embed = discord.Embed(
        title=lines.CARD_TITLE.format(number=report.number),
        description=report.what[:WHAT_MAX],
        colour=COLOUR,
        timestamp=datetime.fromtimestamp(report.created_at, tz=timezone.utc),  # shown in each reader's own time
    )
    if report.doing:
        embed.add_field(name=lines.CARD_DOING, value=report.doing[:DOING_MAX], inline=False)
    embed.add_field(name=lines.CARD_FROM, value=f"<@{report.reporter_id}> ({report.reporter_name})", inline=True)
    embed.add_field(name=lines.CARD_WHERE, value=report.where or lines.CARD_DM, inline=True)
    embed.add_field(name=lines.CARD_VERSION, value=report.version, inline=True)
    return embed
