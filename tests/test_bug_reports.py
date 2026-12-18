"""Tests for /bugreport: the storage (core/database.py), the card (bug_reports/card.py), and where a report goes
(cogs/bug_reports.py) against stand-ins for Discord. Ids are made up."""

from types import SimpleNamespace

import discord

from bug_reports import card, lines
from cogs.bug_reports import BugReports
from tests.conftest import OWNER_ID

ALICE, GUILD, CHANNEL = 2, 50, 60


# ---- Storage


async def test_reports_are_numbered_and_counted(db):
    first = await db.add_bug_report(GUILD, ALICE, "/play broke", "", "v2026.12.18", 1_766_000_000)
    second = await db.add_bug_report(None, ALICE, "from a DM", "typing", "dev", 1_766_000_060)
    assert second == first + 1
    assert await db.count_open_bug_reports() == 2


async def test_report_channel_is_per_server_and_can_be_cleared(db):
    await db.set_bug_report_channel(GUILD, CHANNEL)
    await db.set_bug_report_channel(GUILD, CHANNEL + 1)  # picking again replaces it
    await db.set_bug_report_channel(GUILD + 1, CHANNEL)
    assert await db.get_bug_report_channels() == {GUILD: CHANNEL + 1, GUILD + 1: CHANNEL}
    await db.clear_bug_report_channel(GUILD)
    assert await db.get_bug_report_channels() == {GUILD + 1: CHANNEL}


# ---- The card


def _report(**changes) -> card.Report:
    fields = {
        "number": 7,
        "what": "The VJ played Sitya Loss at 400% volume",
        "doing": "/volume 200",
        "reporter_id": ALICE,
        "reporter_name": "alice",
        "where": "#music in Ugandan Commandos",
        "version": "v2026.12.18",
        "created_at": 1_766_000_000,
    }
    return card.Report(**(fields | changes))


def test_card_shows_the_report():
    embed = card.build(_report())
    assert embed.title == "🐞 Bug #7"
    assert embed.description == "The VJ played Sitya Loss at 400% volume"
    fields = {field.name: field.value for field in embed.fields}
    assert fields[lines.CARD_DOING] == "/volume 200"
    assert fields[lines.CARD_FROM] == f"<@{ALICE}> (alice)"
    assert fields[lines.CARD_VERSION] == "v2026.12.18"


def test_card_from_a_dm_without_doing():
    embed = card.build(_report(doing="", where=None))
    fields = {field.name: field.value for field in embed.fields}
    assert lines.CARD_DOING not in fields
    assert fields[lines.CARD_WHERE] == lines.CARD_DM


# ---- Where it goes


class _Inbox:  # pylint: disable=too-few-public-methods
    """Stands in for a channel or a user: remembers what was sent, or fails like Discord does."""

    def __init__(self, fails: bool = False):
        self.sent, self.fails, self.name = [], fails, "bugs"

    async def send(self, **kwargs):
        if self.fails:
            raise discord.HTTPException(SimpleNamespace(status=403, reason="Forbidden"), "nope")
        self.sent.append(kwargs)


def _cog(db, owner_inbox: _Inbox) -> BugReports:
    bot = SimpleNamespace(db=db, get_user=lambda user_id: owner_inbox if user_id == OWNER_ID else None)
    return BugReports(bot)


async def test_without_a_channel_it_goes_to_the_owner_without_pinging(db):
    owner = _Inbox()
    cog = _cog(db, owner)
    assert await cog.post(None, card.build(_report()))
    assert len(owner.sent) == 1
    assert owner.sent[0]["allowed_mentions"].users is False  # AllowedMentions.none()


async def test_a_channel_that_fails_falls_back_to_the_owner(db, monkeypatch):
    owner, channel = _Inbox(), _Inbox(fails=True)
    cog = _cog(db, owner)
    monkeypatch.setattr(cog, "report_channel", lambda guild: channel)
    assert await cog.post(SimpleNamespace(id=GUILD), card.build(_report()))
    assert len(owner.sent) == 1


async def test_nowhere_to_go_says_so(db):
    cog = _cog(db, _Inbox(fails=True))
    assert not await cog.post(None, card.build(_report()))


def test_one_report_a_minute(db, monkeypatch):
    cog = _cog(db, _Inbox())
    clock = [1000.0]
    monkeypatch.setattr("cogs.bug_reports.time.monotonic", lambda: clock[0])
    assert cog.cooldown_left(ALICE) == 0
    cog.last_report[ALICE] = clock[0]
    clock[0] += 20
    assert cog.cooldown_left(ALICE) == 40
    clock[0] += 40
    assert cog.cooldown_left(ALICE) == 0
