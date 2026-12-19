"""Feature switches: which areas of the bot are on in each server (2026-12, now that the bot lives in several).

Every feature is on until a VIP switches it off with /setup features. An off feature's commands answer "not in this
server" (bot.py's global check) and /help leaves it out. The switches cover areas that only make sense in some
servers; the ones that are already off until set up (the rank ladder, personal voice channels, event alerts) don't
need one. Hiding a command from the / menu for some roles or channels stays Discord's job: Server Settings →
Integrations → VideoJoker.
"""

from typing import NamedTuple, Optional


class Feature(NamedTuple):
    label: str  # how /setup features and /setup show name it
    cogs: tuple[str, ...]  # the cogs whose commands it switches (their names as discord.py knows them)


FEATURES = {
    "music": Feature("Music", ("Music",)),
    "osrs": Feature("Old School RuneScape", ("Osrs",)),
    "minecraft": Feature("Minecraft", ("Minecraft",)),
    "raffles": Feature("Raffles", ("Raffle",)),
    "games": Feature("Games and fun", ("Games", "Fun")),
}


def feature_of_cog(cog_name: Optional[str]) -> Optional[str]:
    """Which feature a cog belongs to, or None if no switch covers it (it's always on)."""
    return next((key for key, feature in FEATURES.items() if cog_name in feature.cogs), None)


def cogs_switched_off(features_off: set[str]) -> set[str]:
    """Every cog name belonging to these switched-off features (for /help, which goes by cogs)."""
    return {cog for key in features_off if key in FEATURES for cog in FEATURES[key].cogs}
