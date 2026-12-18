"""The VJ's music commands. Thin on purpose: commands check who's asking, then hand off to music/player.py."""

import asyncio
import logging

import aiohttp
import discord
from discord import app_commands
from discord.ext.commands import Cog

from music import lines
from music.catalogs import LinkNotReadable, TidalNotConfigured
from music.player import GuildPlayer
from music.sources import TrackNotFound, fetch_tracks, log_optional_settings
from music.ui import now_playing_embed, queue_embed

SHUTDOWN_TIMEOUT = 5  # seconds; Client.close() disconnects from voice after this anyway
VOICE_CONNECT_TIMEOUT = 20  # seconds to get into a voice channel before giving up with a message


class NotInVoice(app_commands.CheckFailure):
    """Raised with the VJ line to show when a voice precondition fails; the cog's error handler sends it."""


class Music(Cog, name="Music"):
    """A cog that provides music commands"""

    def __init__(self, bot):
        logging.info("Music cog initialized.")
        self.bot = bot
        self.players: dict[int, GuildPlayer] = {}  # one player per guild (server)

    async def cog_load(self):
        log_optional_settings()  # which extras (Spotify, cookies, SoundCloud) are on, in the startup log

    async def cog_unload(self):
        """discord.py runs this when the bot shuts down (a deploy, or Ctrl+C). The music is about to stop and
        the old buttons die with this process, so retire the cards and tell anyone who was listening.

        Capped at a few seconds: the host expects a clean exit quickly (CLAUDE.md, "Production hosting").
        """
        players, self.players = list(self.players.values()), {}
        goodbyes = [player.disconnect(lines.RESTARTING if player.current else None) for player in players]
        try:
            await asyncio.wait_for(asyncio.gather(*goodbyes), timeout=SHUTDOWN_TIMEOUT)
        except asyncio.TimeoutError:
            logging.warning("Music took over %s s to shut down; the bot is closing anyway.", SHUTDOWN_TIMEOUT)

    # ---- helpers -------------------------------------------------------------------------------------------

    def _user_channel(self, interaction: discord.Interaction) -> discord.VoiceChannel:
        """The voice channel the user is in, or a NotInVoice error with the VJ's line."""
        voice = getattr(interaction.user, "voice", None)
        if voice is None or voice.channel is None:
            raise NotInVoice(lines.NOT_IN_VOICE)
        return voice.channel

    def _live_player(self, guild_id: int) -> GuildPlayer | None:
        """The guild's player, if it's still connected (the idle timeout disconnects quietly)."""
        player = self.players.get(guild_id)
        if player is not None and not player.voice.is_connected():
            self.players.pop(guild_id, None)
            player.forget()  # stop its play loop, so a later player never shares the voice with a ghost one
            return None
        return player

    async def _connect(self, channel: discord.VoiceChannel) -> discord.VoiceClient:
        """Joins `channel`, cleaning up after a voice connection the cog lost track of first.

        discord.py keeps one voice connection per server (guild.voice_client). If ours dropped mid-song, it may
        still be holding it while it reconnects, and channel.connect() then fails with "Already connected to a
        voice channel" (14 times in the log by 2026-12-18). So: reuse it if it's back up, otherwise close it.
        """
        leftover = channel.guild.voice_client
        if isinstance(leftover, discord.VoiceClient):
            if leftover.is_connected():
                if leftover.channel != channel:
                    await leftover.move_to(channel)
                return leftover
            await leftover.disconnect(force=True)
        try:
            return await channel.connect(self_deaf=True, timeout=VOICE_CONNECT_TIMEOUT)
        except asyncio.TimeoutError as error:
            logging.warning("Joining voice in guild %s timed out after %s s", channel.guild.id, VOICE_CONNECT_TIMEOUT)
            raise NotInVoice(lines.VOICE_TIMEOUT) from error

    async def _player_for(self, interaction: discord.Interaction, connect: bool) -> GuildPlayer:
        """Finds (or with connect=True, creates) the player, checking the user is in the same voice channel."""
        channel = self._user_channel(interaction)
        player = self._live_player(interaction.guild_id)
        if player is None:
            if not connect:
                raise NotInVoice(lines.NOT_CONNECTED)
            voice = await self._connect(channel)
            player = GuildPlayer(self.bot, voice, interaction.channel)
            self.players[interaction.guild_id] = player
            return player
        if player.voice.channel != channel:
            raise NotInVoice(lines.say(lines.WRONG_CHANNEL, channel=player.voice.channel.name))
        return player

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        """Shows the VJ's line for voice checks; everything else goes to the bot's global handler."""
        if isinstance(error, NotInVoice):
            if interaction.response.is_done():
                await interaction.followup.send(str(error), ephemeral=True)
            else:
                await interaction.response.send_message(str(error), ephemeral=True)
            return
        await self.bot.on_app_command_error(interaction, error)

    @Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, _before: discord.VoiceState, after: discord.VoiceState
    ):
        """If someone kicks the VJ out of voice (or it leaves), forget the player so the next /play starts clean."""
        if member.id != self.bot.user.id or after.channel is not None:
            return
        player = self.players.pop(member.guild.id, None)
        if player is not None:
            await player.disconnect()

    # ---- commands ------------------------------------------------------------------------------------------

    @app_commands.command(name='leave', description='Leaves the voice channel and clears the queue.')
    async def leave(self, interaction: discord.Interaction) -> None:
        player = self.players.pop(interaction.guild_id, None)
        if player is None:
            await interaction.response.send_message(lines.NOT_CONNECTED, ephemeral=True)
            return
        await player.disconnect()
        await interaction.response.send_message(lines.LEFT)

    @app_commands.command(name='play', description='Plays a song from a link or search query.')
    @app_commands.describe(
        query='A YouTube, SoundCloud or Spotify link (track, playlist, album), or words to search.',
        play_next='Put it at the front of the queue.',
    )
    async def play(
        self, interaction: discord.Interaction, query: app_commands.Range[str, 1, 500], play_next: bool = False
    ) -> None:
        # Joining voice and looking a track up can take a few seconds; deferring tells Discord "thinking..."
        # so the command doesn't time out (it has to be answered within 3 seconds otherwise).
        await interaction.response.defer()
        player = await self._player_for(interaction, connect=True)
        try:
            tracks, playlist_title = await fetch_tracks(query, interaction.user.id, interaction.user.display_name)
        except TrackNotFound:
            await interaction.followup.send(lines.say(lines.NOT_FOUND, query=query), ephemeral=True)
            return
        except TidalNotConfigured:
            await interaction.followup.send(lines.TIDAL_NOT_CONFIGURED, ephemeral=True)
            return
        except LinkNotReadable as error:
            logging.warning("Couldn't read the track list for %r: %s", query, error)
            line = lines.LINK_UNAVAILABLE if error.temporary else lines.LINK_FAILED
            await interaction.followup.send(lines.say(line, service=error.service), ephemeral=True)
            return
        except aiohttp.ClientError as error:  # anything the services didn't catch themselves
            logging.warning("Lookup failed for %r: %s", query, error)
            await interaction.followup.send(lines.say(lines.LINK_FAILED, service="That service"), ephemeral=True)
            return

        # Post the now-playing card wherever /play was last used
        player.text_channel = interaction.channel
        position = player.enqueue(tracks, play_next=play_next)

        if playlist_title:
            reply = lines.say(lines.QUEUED_MANY, count=len(tracks), title=playlist_title)
        elif play_next and player.current is not None:
            reply = lines.say(lines.QUEUED_NEXT, title=tracks[0].title)
        else:
            reply = lines.say(lines.QUEUED, title=tracks[0].title, position=position)
        await interaction.followup.send(reply)

    @app_commands.command(name='skip', description='Skips the currently playing song.')
    async def skip(self, interaction: discord.Interaction) -> None:
        player = await self._player_for(interaction, connect=False)
        if not player.is_playing:
            await interaction.response.send_message(lines.NOTHING_PLAYING, ephemeral=True)
            return
        player.skip()
        await interaction.response.send_message(lines.say(lines.SKIPPED))

    @app_commands.command(name='queue', description="What's coming up. Add remove to take a song out.")
    @app_commands.describe(
        page='Page number, ten songs per page.',
        remove='Take out the song with this number (the number next to it in the queue).',
    )
    async def queue(
        self,
        interaction: discord.Interaction,
        page: app_commands.Range[int, 1, 1000] = 1,
        remove: app_commands.Range[int, 1, 10000] = None,
    ) -> None:
        player = self._live_player(interaction.guild_id)
        if player is None:
            await interaction.response.send_message(lines.NOT_CONNECTED, ephemeral=True)
            return
        if remove is not None:  # what /remove used to do
            track = player.queue.remove(remove)
            if track is None:
                await interaction.response.send_message(lines.say(lines.BAD_POSITION, position=remove), ephemeral=True)
                return
            await interaction.response.send_message(lines.say(lines.REMOVED, title=track.title))
            await player.refresh_now_playing()
            return
        await interaction.response.send_message(embed=queue_embed(player, page))

    @app_commands.command(name='nowplaying', description="Shows what's playing, with the controls.")
    async def nowplaying(self, interaction: discord.Interaction) -> None:
        player = self._live_player(interaction.guild_id)
        if player is None or player.current is None:
            await interaction.response.send_message(lines.NOTHING_PLAYING, ephemeral=True)
            return
        await interaction.response.send_message(embed=now_playing_embed(player), ephemeral=True)
        # Move the card with its buttons to this channel so people here can use them
        await player.repost_now_playing(interaction.channel)

    @app_commands.command(name='volume', description='Shows or sets the volume (0-200%).')
    @app_commands.describe(level='New volume in percent. Leave empty to see the current level.')
    async def volume(self, interaction: discord.Interaction, level: app_commands.Range[int, 0, 200] = None) -> None:
        player = await self._player_for(interaction, connect=False)
        if level is None:
            await interaction.response.send_message(lines.say(lines.VOLUME_SHOW, volume=player.volume))
            return
        player.set_volume(level)
        await interaction.response.send_message(lines.say(lines.VOLUME_SET, volume=level))
        await player.refresh_now_playing()

    # /effects is a stub (Morgan's to build), so it stays out of the / menu until it does something
    # (Morgan, 2026-11-16: no placeholders in the menu). To bring it back, put these decorators back on:
    # @app_commands.command(name='effects', description='Applies an audio effect to the music.')
    # @app_commands.choices(
    #     effect=[
    #         app_commands.Choice(name='Nightcore', value='nightcore'),
    #         app_commands.Choice(name='Bass Boosted', value='bass_boosted'),
    #         app_commands.Choice(name='8D Audio', value='8d_audio'),
    #     ]
    # )
    async def effects(self, interaction: discord.Interaction, effect: app_commands.Choice[str]) -> None:

        # TODO: Implement audio effects
        await interaction.response.send_message(f"Stub: Applies effect '{effect.name}'", ephemeral=True)


async def setup(bot):
    await bot.add_cog(Music(bot))
