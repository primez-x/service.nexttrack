# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)

from __future__ import absolute_import, division, unicode_literals
from xbmc import Player
from api import Api
from state import State
from utils import get_setting_bool


class NextTrackPlayer(Player):
    """Service class for playback monitoring (music-focused)"""
    last_file = None
    track = False

    def __init__(self):
        self.api = Api()
        self.state = State()
        Player.__init__(self)

    def set_last_file(self, filename):
        self.state.last_file = filename

    def get_last_file(self):
        return self.state.last_file

    def is_tracking(self):
        return self.state.track

    def disable_tracking(self):
        self.state.track = False

    def enable_tracking(self):
        self.state.track = True

    def reset_queue(self):
        if self.state.queued:
            self.api.reset_queue()
            self.state.queued = False

    def _check_music(self):
        """Enable tracking when any audio is playing."""
        # A file started after a pause plays unpaused without onPlayBackResumed.
        self.state.pause = False
        if not self.isPlayingAudio():
            return
        # The new stream consumes the handoff. The final track must clean up.
        self.state.playing_next = False
        if get_setting_bool('disableNextTrack', cache=True):
            self.state.track = False
            self.reset_queue()
            return
        self.state.track = True
        self.reset_queue()

    if callable(getattr(Player, 'onAVStarted', None)):
        def onAVStarted(self):  # pylint: disable=invalid-name
            """Called when Kodi has an audiostream."""
            self._check_music()
    else:
        def onPlayBackStarted(self):  # pylint: disable=invalid-name
            """Called when Kodi starts playing a file."""
            self._check_music()

    def onPlayBackPaused(self):  # pylint: disable=invalid-name
        self.state.pause = True

    def onPlayBackResumed(self):  # pylint: disable=invalid-name
        self.state.pause = False

    def onPlayBackStopped(self):  # pylint: disable=invalid-name
        """Called when user stops playing a file."""
        self.reset_queue()
        self.api.reset_addon_data()
        Api.clear_caches()
        self.state.reset()

    def onPlayBackEnded(self):  # pylint: disable=invalid-name
        """Called when Kodi has ended playing a file."""
        self.reset_queue()
        if not self.state.playing_next:
            self.api.reset_addon_data()
            Api.clear_caches()
            self.state.reset()

    def onPlayBackError(self):  # pylint: disable=invalid-name
        """Called when playback stops due to an error."""
        self.reset_queue()
        self.api.reset_addon_data()
        Api.clear_caches()
        self.state.reset()


_PLAYER = None


def get_player():
    """Return the service-wide NextTrackPlayer instance.

    Kodi delivers every player callback to every xbmc.Player instance, so all
    modules must share one instance to handle each event exactly once.
    """
    global _PLAYER  # pylint: disable=global-statement
    if _PLAYER is None:
        _PLAYER = NextTrackPlayer()
    return _PLAYER
