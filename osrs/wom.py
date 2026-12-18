"""A tiny Wise Old Man client. It answers one question: who's in a server's clan?

A clan's group on Wise Old Man (ours: https://wiseoldman.net/groups/7117) syncs with the in-game clan by itself,
so its member list is the clan's member list. Reading it is public: no key or verification code needed.
Each server picks its clan's group with /setup osrs clan (2026-12); before that, 7117 was the only one.
"""

import logging
import time
from typing import NamedTuple, Optional

import aiohttp

from osrs.accounts import rsn_key

WOM_API = "https://api.wiseoldman.net/v2"
# "Ugandans": the clan the bot was made for, and the only one before clans were per server
FIRST_CLAN_GROUP_ID = 7117
FIRST_CLAN_NAME = "Ugandans"
# WOM asks every app to identify itself, so they can get in touch instead of banning an unknown caller
USER_AGENT = "VideoJoker Discord bot (github.com/morgan-vanv/VideoJoker)"
CACHE_SECONDS = 10 * 60  # the member list barely changes; asking at most every 10 minutes is polite


class Clan(NamedTuple):
    name: str
    member_keys: frozenset[str]  # everyone's rsn_key


# group id -> (when we fetched it, the clan). One small cache for every server's clan.
_cache: dict[int, tuple[float, Clan]] = {}


def member_keys_from_group(group: dict) -> frozenset[str]:
    """Pulls the members' names out of WOM's "group details" answer.

    It looks like {"name": "Ugandans", "memberships": [{"role": ..., "player": {"username": "swannobi", ...}}, ...]}.
    A frozenset is a set that can't be changed afterwards, which is what you want for a shared cache.
    """
    return frozenset(rsn_key(membership["player"]["username"]) for membership in group.get("memberships", []))


async def fetch_clan(session: aiohttp.ClientSession, group_id: int) -> Optional[Clan]:
    """The clan in this Wise Old Man group (its name and members), or None if it can't be read right now (or the
    group doesn't exist). Callers treat None as "don't know": the bot then just asks people instead of guessing."""
    cached = _cache.get(group_id)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    try:
        async with session.get(
            f"{WOM_API}/groups/{group_id}",
            headers={"User-Agent": USER_AGENT},
            timeout=aiohttp.ClientTimeout(total=10),
        ) as response:
            response.raise_for_status()  # turns 404 (no such group), 429 (too many requests), 500 etc. into an exception
            group = await response.json()
            clan = Clan(str(group.get("name") or group_id), member_keys_from_group(group))
    except (aiohttp.ClientError, TimeoutError, KeyError, ValueError, AttributeError) as error:
        logging.warning("Couldn't read clan group %s from Wise Old Man: %s", group_id, error)
        return None
    _cache[group_id] = (time.monotonic(), clan)
    return clan
