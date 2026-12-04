# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)

from __future__ import absolute_import, division, unicode_literals
from xbmc import PlayList, getCondVisibility
from api import Api
from player import get_player
from state import State
from utils import log as ulog


class PlayItem:
    _shared_state = {}

    def __init__(self):
        self.__dict__ = self._shared_state
        self.api = Api()
        self.player = get_player()
        self.state = State()

    def log(self, msg, level=2, *args):  # pylint: disable=keyword-arg-before-vararg
        ulog(msg, *args, name=self.__class__.__name__, level=level)

    def get_playlist(self):
        """Return a Kodi PlayList handle for the active playlist."""
        return PlayList(self.api.get_playlistid())

    def get_playlist_position(self, playlist=None):
        """Playlist position Kodi plays next, or None when no item follows."""
        if getCondVisibility('Playlist.IsRepeatOne'):
            return None  # the same song again
        if playlist is None:
            playlist = self.get_playlist()
        position = playlist.getposition()
        size = playlist.size()
        if size > 1 and position < (size - 1):
            return position + 1
        if size > 1 and getCondVisibility('Playlist.IsRepeat'):
            return 0  # repeat all wraps around
        return None

    def get_playlist_file(self, position, playlist=None):
        """File of the playlist item at position, or None."""
        if position is None:
            return None
        if playlist is None:
            playlist = self.get_playlist()
        try:
            return playlist[position].getPath()
        except (IndexError, RuntimeError, TypeError, AttributeError):
            return None

    def get_playlist_next_info(self, playlist=None):
        """Return (next_position, next_file) using one PlayList instance."""
        if playlist is None:
            playlist = self.get_playlist()
        position = self.get_playlist_position(playlist=playlist)
        if position is None:
            return None, None
        return position, self.get_playlist_file(position, playlist=playlist)

    def get_next(self):
        """Get next track to play, based on current music source."""
        track = None
        source = None
        position = self.get_playlist_position()
        has_addon_data = self.api.has_addon_data()

        if has_addon_data:
            track = self.api.handle_addon_lookup_of_next_track()
            current_track = self.api.handle_addon_lookup_of_current_track()
            if current_track:
                self.state.current_track_id = current_track.get('trackid')
            source = 'addon' if position is None else 'playlist'

        elif position is not None:
            track = self.api.get_next_in_playlist(position)
            source = 'playlist'

        return track, source
