# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)

from __future__ import absolute_import, division, unicode_literals
import time
from xbmc import Monitor
from api import Api
from player import get_player
from playitem import PlayItem
from state import State
from nexttrack import NextTrack, skin_owns_overlay
from utils import calculate_progress_steps, event, get_setting_bool, log as ulog

# Outcomes of a Next Track popup (see PlaybackManager.launch_popup)
POPUP_PLAYED = 'played'    # countdown finished and the next item was started
POPUP_DONE = 'done'        # countdown finished (or nothing to do); Kodi advances itself
POPUP_ABORTED = 'aborted'  # user sought out of the trigger zone; re-arm for this track
POPUP_CLOSED = 'closed'    # playback moved on (file, playlist position or track changed)
POPUP_DISMISSED = 'dismissed'  # disabled or duration changed; no re-arm for this track
POPUP_STOPPED = 'stopped'  # player was not running when the popup started

UPDATE_INTERVAL_SEC = 0.25
PAUSED_INTERVAL_SEC = 0.5
PLAYLIST_FALLBACK_SEC = 1.0


class PlaybackManager:
    _shared_state = {}

    def __init__(self, monitor=None):
        self.__dict__ = self._shared_state
        self.api = Api()
        self.play_item = PlayItem()
        self.state = State()
        self.player = get_player()
        if monitor is not None:
            self._monitor = monitor
        elif '_monitor' not in self.__dict__:
            self._monitor = None

    def log(self, msg, level=2, *args):  # pylint: disable=keyword-arg-before-vararg
        ulog(msg, *args, name=self.__class__.__name__, level=level)

    def launch_next_track(self):
        """Run the Next Track popup for the current track and return its result."""
        track, source = self.play_item.get_next()
        if not track:
            self.log('Error: no track could be found to play next...exiting', 1)
            return None
        self.log('next track found', 2)
        result = self.launch_popup(track, source)
        play_next = result == POPUP_PLAYED
        # The playback callback can consume the handoff before launch_popup returns.
        if not play_next:
            self.state.playing_next = False

        if result == POPUP_ABORTED:
            # User sought back out of the trigger zone: keep the queued item and
            # add-on data so the popup can re-arm later in the same track.
            self.log('popup aborted, re-arming for the current track', 2)
            return result

        if source != 'playlist' and not play_next and self.state.queued:
            self.state.queued = self.api.dequeue_next_item()
        if result == POPUP_STOPPED:
            self.log('Stopping playback', 2)
            self.player.stop()

        self.api.reset_addon_data()
        return result

    def launch_popup(self, track, source=None):
        """Show the popup and act on the outcome; returns a POPUP_* result."""
        track_id = track.get('trackid')
        if self.state.current_track_id == track_id:
            return POPUP_DONE

        if source != 'playlist' and not self.state.queued:
            self.state.queued = self.api.queue_next_item(track)

        if skin_owns_overlay():
            if source == 'playlist':
                self.log('playlist source under own-overlay skin: skipping countdown', 2)
                return POPUP_DONE
            result = self.show_popup_and_wait(track, None, source)
        else:
            next_track_widget = NextTrack()
            try:
                next_track_widget.set_source(source)
                result = self.show_popup_and_wait(track, next_track_widget, source)
            finally:
                # Always clear the overlay, even if the countdown raised.
                next_track_widget.close()

        if result != POPUP_DONE:
            return result

        if not self.state.track:
            self.log('exit launch_popup early due to disabled tracking', 2)
            return POPUP_DONE

        if source == 'playlist':
            self.log('playlist source: overlay only, letting Kodi auto-advance', 2)
            return POPUP_DONE

        if get_setting_bool('disableNextTrack', cache=True):
            self.state.track = False
            return POPUP_DISMISSED

        self.log('playing next track', 2)
        if self.state.current_track_id is not None:
            event(message='NEXTTRACKPLAYEDSIGNAL', data={'trackid': self.state.current_track_id}, encoding='base64')

        self.state.playing_next = True
        if self.api.has_addon_data():
            self.api.play_addon_item()
        elif self.state.queued:
            self.player.playnext()

        return POPUP_PLAYED

    def show_popup_and_wait(self, track, next_track_widget, source=None):
        """Show non-blocking overlay until track ends or time runs out.

        Returns POPUP_DONE when the countdown ran out, POPUP_ABORTED when the
        user sought out of the trigger zone, POPUP_CLOSED when playback moved
        on, and POPUP_STOPPED when the player was no longer running.
        The caller is responsible for closing the widget.
        """
        try:
            play_time = self.player.getTime()
            total_time = self.player.getTotalTime()
        except RuntimeError:
            self.log('exit early because player is no longer running', 2)
            return POPUP_STOPPED

        playlist = None
        if source == 'playlist':
            get_playlist = getattr(self.play_item, 'get_playlist', None)
            if callable(get_playlist):
                playlist = get_playlist()

        playback_snapshot = self._playback_snapshot(source, playlist=playlist)
        if playback_snapshot is None:
            return POPUP_STOPPED

        period_sec = total_time - play_time
        runtime = track.get('runtime') or track.get('duration')
        if next_track_widget is not None:
            progress_step_size = calculate_progress_steps(
                period_sec, update_interval_sec=UPDATE_INTERVAL_SEC
            )
            next_track_widget.set_item(track)
            next_track_widget.set_progress_step_size(progress_step_size)
            next_track_widget.show(remaining=period_sec)

        initial_total_time = total_time
        notification_threshold = self.api.notification_time(total_time=total_time)
        monitor = self._monitor if self._monitor is not None else Monitor()
        if hasattr(self.state, 'playlist_dirty'):
            self.state.playlist_dirty = False
        last_playlist_check = time.monotonic()
        last_playlist_play_time = play_time

        while self.player.isPlaying() and (total_time - play_time > 1):
            if get_setting_bool('disableNextTrack', cache=True):
                self.state.track = False
                return POPUP_DISMISSED
            if monitor.abortRequested():
                # Service restart (add-on update) or Kodi exit: clear the
                # overlay now, Kodi kills a service that does not exit in time
                self.log('closing overlay because Kodi requested an abort', 2)
                return POPUP_CLOSED
            previous_play_time = play_time
            try:
                play_time = self.player.getTime()
                total_time = self.player.getTotalTime()
            except RuntimeError:
                return POPUP_CLOSED

            check_playlist = False
            if source == 'playlist':
                now = time.monotonic()
                dirty = getattr(self.state, 'playlist_dirty', False)
                if (dirty
                        or now - last_playlist_check >= PLAYLIST_FALLBACK_SEC
                        or abs(play_time - last_playlist_play_time) >= PLAYLIST_FALLBACK_SEC):
                    check_playlist = True
                    if dirty:
                        self.state.playlist_dirty = False
                    last_playlist_check = now
                    last_playlist_play_time = play_time

            if self._playback_snapshot_changed(
                    playback_snapshot, source,
                    check_playlist=check_playlist, playlist=playlist):
                return POPUP_CLOSED

            remaining = total_time - play_time
            # User rewound out of the notification zone: hide overlay so we don't show "130 sec until next track"
            if (remaining > notification_threshold
                    and (play_time < previous_play_time or total_time <= initial_total_time)):
                self.log('closing overlay because playback left the notification zone', 2)
                return POPUP_ABORTED
            if (remaining > notification_threshold
                    or abs(total_time - initial_total_time) > initial_total_time * 0.1):
                self.log('closing overlay because track duration changed', 2)
                return POPUP_DISMISSED
            if self.state.pause:
                # Nothing moves while paused: check twice a second only.
                if monitor.waitForAbort(PAUSED_INTERVAL_SEC):
                    self.log('closing overlay because Kodi requested an abort', 2)
                    return POPUP_CLOSED
                continue
            if next_track_widget is not None:
                if next_track_widget.maybe_demote_for_osd():
                    # User opened the music/video OSD: focus is back there and
                    # the countdown continues as a passive toast
                    self.log('demoted overlay because an interactive OSD opened', 2)
                next_track_widget.update_progress_control(
                    remaining=remaining, runtime=runtime, period=period_sec)
            if monitor.waitForAbort(UPDATE_INTERVAL_SEC):
                self.log('closing overlay because Kodi requested an abort', 2)
                return POPUP_CLOSED

        return POPUP_DONE

    def _playlist_next_info(self, playlist=None):
        get_info = getattr(self.play_item, 'get_playlist_next_info', None)
        if callable(get_info):
            return get_info(playlist=playlist)
        position = self.play_item.get_playlist_position()
        return position, self.play_item.get_playlist_file(position)

    def _playback_snapshot(self, source, playlist=None):
        try:
            player_file = self.player.getPlayingFile()
        except RuntimeError:
            self.log('exit early because player file is no longer available', 2)
            return None

        playlist_position = None
        playlist_file = None
        if source == 'playlist':
            playlist_position, playlist_file = self._playlist_next_info(playlist=playlist)

        return {
            'file': player_file,
            'playlist_position': playlist_position,
            'playlist_file': playlist_file,
            'current_track_id': self.state.current_track_id,
        }

    def _playback_snapshot_changed(self, snapshot, source, check_playlist=True, playlist=None):
        try:
            player_file = self.player.getPlayingFile()
        except RuntimeError:
            self.log('closing overlay because player file is no longer available', 2)
            return True

        if player_file != snapshot.get('file'):
            self.log('closing overlay because player file changed', 2)
            return True

        if source == 'playlist' and check_playlist:
            playlist_position, playlist_file = self._playlist_next_info(playlist=playlist)
            if playlist_position != snapshot.get('playlist_position'):
                self.log('closing overlay because playlist position changed', 2)
                return True
            if playlist_file != snapshot.get('playlist_file'):
                self.log('closing overlay because the next playlist item changed', 2)
                return True

        if self.state.current_track_id != snapshot.get('current_track_id'):
            self.log('closing overlay because active track changed', 2)
            return True

        return False
