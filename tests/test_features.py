"""Feature switches (core/features.py, /setup features) and per-server event reminder times (2026-12)."""

from core.features import FEATURES, cogs_switched_off, feature_of_cog
from event_alerts import rules
from tests.real_commands import build_bot, commands_by_name

SERVER, OTHER_SERVER = 500, 600


# ---- which commands a switch covers


def test_cogs_belong_to_their_feature():
    assert feature_of_cog("Music") == "music"
    assert feature_of_cog("Fun") == "games" and feature_of_cog("Games") == "games"
    assert feature_of_cog("Setup") is None  # /setup always works, or a switched-off feature couldn't come back
    assert feature_of_cog(None) is None  # a command outside any cog
    assert cogs_switched_off({"games", "osrs"}) == {"Games", "Fun", "Osrs"}


async def test_every_switch_names_real_cogs_and_covers_their_commands():
    # bot.py finds a command's feature through the cog it lives in (command.binding), subcommands included
    real = commands_by_name(build_bot())
    seen = {feature_of_cog(command.binding.qualified_name) for command in real.values() if command.binding}
    assert set(FEATURES) <= seen
    assert feature_of_cog(real["osrs register"].binding.qualified_name) == "osrs"
    assert feature_of_cog(real["play"].binding.qualified_name) == "music"


# ---- storage


async def test_features_are_on_until_switched_off_per_server(db, tmp_path):
    assert db.feature_on(SERVER, "music")
    await db.set_feature(SERVER, "music", False)
    assert not db.feature_on(SERVER, "music")
    assert db.feature_on(OTHER_SERVER, "music")
    assert db.feature_on(None, "music")  # DMs have no server to switch it off in
    assert db.feature_on(SERVER, None)  # commands without a switch always run

    restarted = type(db)(db_path=tmp_path / "test.db")
    await restarted.setup()
    try:
        assert not restarted.feature_on(SERVER, "music")
        await restarted.set_feature(SERVER, "music", True)
        assert restarted.feature_on(SERVER, "music")
    finally:
        await restarted.close()


async def test_event_reminder_times_are_per_server(db):
    await db.set_event_alert_channel(SERVER, 1)
    await db.set_event_alert_channel(OTHER_SERVER, 2)
    assert await db.get_event_alert_times() == {}
    await db.set_event_alert_times(SERVER, "2h, 15m")
    assert await db.get_event_alert_times() == {SERVER: "2h, 15m"}
    await db.set_event_alert_channel(SERVER, 3)  # moving the channel keeps the times
    assert await db.get_event_alert_times() == {SERVER: "2h, 15m"}
    await db.set_event_alert_times(SERVER, None)  # back to the default
    assert await db.get_event_alert_times() == {}


def test_saved_times_read_back_the_same():
    # cogs/event_alerts.py saves what describe_reminders says for each time, comma-separated
    reminders = rules.parse_reminders("1d, 90m, 1h")
    saved = ", ".join(rules.describe_reminders((minutes,)) for minutes in reminders)
    assert rules.parse_reminders(saved) == reminders
