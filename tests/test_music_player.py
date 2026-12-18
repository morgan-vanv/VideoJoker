"""The music player's guards (music/player.py). No Discord: a stand-in channel records what would be posted."""

from music.player import GuildPlayer
from music.queue import Queue, Track


class _Channel:  # pylint: disable=too-few-public-methods
    def __init__(self):
        self.sent = []

    async def send(self, *args, **kwargs):
        self.sent.append((args, kwargs))


def _player() -> GuildPlayer:
    """A GuildPlayer without its play loop or a voice connection: only what _announce_track reads."""
    player = GuildPlayer.__new__(GuildPlayer)
    player.queue = Queue()
    player.text_channel = _Channel()
    player.now_playing_message = None
    player._announced_track = None  # pylint: disable=protected-access
    return player


async def test_no_card_for_a_song_that_was_already_skipped():
    # 2026-12-15: the song was stopped while the old card was retired, and building the new card crashed the loop
    player = _player()
    player.queue.current = None
    await player._announce_track(Track(title="Gone", search_query="Gone"))  # pylint: disable=protected-access
    assert not player.text_channel.sent
