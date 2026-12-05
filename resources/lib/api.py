# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)

from __future__ import absolute_import, division, unicode_literals
from xbmc import PlayList, PLAYLIST_VIDEO, PLAYLIST_MUSIC
from utils import event, get_int, get_property, get_setting_int, jsonrpc, log as ulog


class Api:
    """API class for Next Track playlist and player operations."""
    _shared_state = {}
    _playerid_cache = None
    _playlistid_cache = None
    _ART_KEYS = ('thumb', 'poster', 'icon', 'fanart', 'landscape', 'clearart', 'clearlogo')
    # Playlist ID and identity of the confirmed add-on-owned entry.
    queued_item = None

    PLAYER_PLAYLIST = {
        'video': PLAYLIST_VIDEO,  # 1
        'audio': PLAYLIST_MUSIC   # 0
    }

    def __init__(self):
        self.__dict__ = self._shared_state
        self.data = {}
        self.encoding = 'base64'

    def log(self, msg, level=2, *args):  # pylint: disable=keyword-arg-before-vararg
        ulog(msg, *args, name=self.__class__.__name__, level=level)

    def has_addon_data(self):
        return self.data

    def reset_addon_data(self):
        self.data = {}

    @staticmethod
    def clear_caches():
        """Invalidate player/playlist ID caches (call when playback stops/ends/errors)."""
        Api._playerid_cache = None
        Api._playlistid_cache = None

    def addon_data_received(self, data, encoding='base64'):
        self.log('addon_data_received called', 2)
        self.data = data
        self.encoding = encoding

    @staticmethod
    def _get_playerid():
        if Api._playerid_cache is not None:
            return Api._playerid_cache

        result = jsonrpc(method='Player.GetActivePlayers')
        result = [
            player for player in result.get('result', [{}])
            if player.get('type', 'audio') in Api.PLAYER_PLAYLIST
        ]

        playerid = get_int(result[0], 'playerid') if result else -1

        if playerid == -1:
            return None

        Api._playerid_cache = playerid
        return playerid

    @staticmethod
    def get_playlistid():
        if Api._playlistid_cache is not None:
            return Api._playlistid_cache

        playerid = Api._get_playerid()
        if playerid is None:
            return Api.PLAYER_PLAYLIST['audio']

        result = jsonrpc(
            method='Player.GetProperties',
            params={
                'playerid': playerid,
                'properties': ['playlistid'],
            }
        )
        playlistid = get_int(
            result.get('result', {}), 'playlistid', Api.PLAYER_PLAYLIST['audio']
        )
        Api._playlistid_cache = playlistid
        return playlistid

    @staticmethod
    def _queue_playlist_items(playlistid):
        """Read a complete playlist snapshot, or None when the RPC fails."""
        try:
            response = jsonrpc(method='Playlist.GetItems', params={
                'playlistid': playlistid,
                'properties': ['file'],
            })
        except (RuntimeError, TypeError, ValueError):
            return None
        if not isinstance(response, dict) or 'error' in response:
            return None
        result = response.get('result')
        if not isinstance(result, dict):
            return None
        items = result.get('items', [])
        limits = result.get('limits')
        if (not isinstance(items, list) or not isinstance(limits, dict)
                or not all(isinstance(item, dict) for item in items)
                or limits.get('start') != 0 or limits.get('end') != len(items)
                or limits.get('total') != len(items)):
            return None
        return items

    @staticmethod
    def _queue_item_positions(items, identity):
        """Find entries with the requested file or library type and ID."""
        if items is None:
            return []
        kind, value = identity
        return [
            position for position, item in enumerate(items)
            if (item.get('file') == value if kind == 'file'
                else item.get('type') == kind and item.get('id') == value)
        ]

    def queue_next_item(self, track):
        self.queued_item = None
        next_item = {}
        if not self.data:
            trackid = track.get('trackid')
            if trackid in (None, -1):
                # Without a valid song id Playlist.Add would be invalid;
                # reporting queued=True made the manager playnext() into
                # whatever happened to follow in the playlist
                self.log('Not queueing next track without a valid trackid', 1)
                return False
            identity = ('song', trackid)
            next_item.update(songid=trackid)
        elif self.data.get('play_url'):
            identity = ('file', self.data['play_url'])
            next_item.update(file=self.data['play_url'])

        if not next_item:
            return False
        playlistid = Api.get_playlistid()
        before = self._queue_playlist_items(playlistid)
        if before is None:
            return False
        try:
            result = jsonrpc(
                method='Playlist.Add',
                id=0,
                params={
                    'playlistid': playlistid,
                    'item': next_item,
                }
            )
        except (RuntimeError, TypeError, ValueError):
            return False
        if not isinstance(result, dict) or 'error' in result or result.get('result') != 'OK':
            return False
        after = self._queue_playlist_items(playlistid)
        # A pre-existing duplicate remains ambiguous even after another copy disappears.
        if (not self._queue_item_positions(before, identity)
                and len(self._queue_item_positions(after, identity)) == 1):
            self.queued_item = (playlistid, identity)
        return True

    def dequeue_next_item(self):
        """Remove only the uniquely identified entry from the original playlist."""
        queued_item, self.queued_item = self.queued_item, None
        if queued_item is None:
            return False
        playlistid, identity = queued_item
        items = self._queue_playlist_items(playlistid)
        positions = self._queue_item_positions(items, identity)
        if len(positions) != 1:
            return False
        try:
            jsonrpc(
                method='Playlist.Remove',
                id=0,
                params={
                    'playlistid': playlistid,
                    'position': positions[0],
                }
            )
        except (RuntimeError, TypeError, ValueError):
            pass
        return False

    @staticmethod
    def reset_queue():
        jsonrpc(
            method='Playlist.Remove',
            id=0,
            params={
                'playlistid': Api.get_playlistid(),
                'position': 0
            }
        )

    @staticmethod
    def _call_tag(tag, method_name, default):
        method = getattr(tag, method_name, None)
        if not callable(method):
            return default
        try:
            return method()
        except (RuntimeError, TypeError, ValueError, AttributeError):
            return default

    @staticmethod
    def _fetch_song_art(songid):
        """Fetch artwork from the audio library for a song with empty playlist art."""
        try:
            result = jsonrpc(method='AudioLibrary.GetSongDetails', params={
                'songid': songid,
                'properties': ['art'],
            })
        except (RuntimeError, TypeError, ValueError):
            return {}
        if not isinstance(result, dict) or 'error' in result:
            return {}
        details = result.get('result', {}).get('songdetails', {})
        art = details.get('art') if isinstance(details, dict) else None
        return art if isinstance(art, dict) else {}

    def _get_playlist_item_direct(self, playlistid, position):
        """
        Read a music playlist entry in O(1) via xbmc.PlayList[position].

        Return None unless the entry is a music item with a music tag title, so the JSON-RPC lookup
        handles video playlist items and untagged items. Reading the music tag of a video item
        would also allocate an empty music tag on the live playlist item.
        """
        if playlistid != PLAYLIST_MUSIC:
            return None
        try:
            playlist = PlayList(playlistid)
            if position < 0 or position >= playlist.size():
                return None
            list_item = playlist[position]
        except (IndexError, RuntimeError, TypeError, AttributeError):
            return None
        if list_item is None:
            return None

        try:
            file_path = list_item.getPath() or ''
            label = list_item.getLabel() or ''
        except (RuntimeError, TypeError, AttributeError):
            return None

        art = {}
        get_art = getattr(list_item, 'getArt', None)
        if callable(get_art):
            for key in self._ART_KEYS:
                try:
                    value = get_art(key)
                except (RuntimeError, TypeError, ValueError):
                    value = ''
                if value:
                    art[key] = value

        get_tag = getattr(list_item, 'getMusicInfoTag', None)
        if not callable(get_tag):
            return None
        try:
            tag = get_tag()
        except (RuntimeError, TypeError, AttributeError):
            return None
        title = self._call_tag(tag, 'getTitle', '') if tag is not None else ''
        if not title:
            return None
        artist = self._call_tag(tag, 'getArtist', '') or ''
        album = self._call_tag(tag, 'getAlbum', '') or ''
        duration = get_int(self._call_tag(tag, 'getDuration', 0), default=0)
        year = get_int(self._call_tag(tag, 'getYear', 0), default=0)
        rating = self._call_tag(tag, 'getRating', None)
        playcount = get_int(self._call_tag(tag, 'getPlayCount', 0), default=0)
        dbid = get_int(self._call_tag(tag, 'getDbId', -1), default=-1)

        if not art and dbid > 0:
            art = self._fetch_song_art(dbid)

        return {
            'id': dbid if dbid > 0 else -1,
            'file': file_path,
            'label': label,
            'title': title,
            'artist': artist,
            'album': album,
            'duration': duration,
            'runtime': duration,
            'year': year if year > 0 else '',
            'rating': rating,
            'playcount': playcount,
            'art': art,
        }

    @staticmethod
    def _get_playlist_item_rpc(playlistid, position):
        """Fallback playlist lookup via Playlist.GetItems JSON-RPC."""
        result = jsonrpc(method='Playlist.GetItems', params={
            'playlistid': playlistid,
            'limits': {'start': position, 'end': position + 1},
            'properties': ['art', 'file', 'playcount', 'rating', 'runtime',
                           'title', 'artist', 'album', 'year', 'duration'],
        })
        items = result.get('result', {}).get('items')
        if not items:
            return None
        return items[0]

    def get_next_in_playlist(self, position):
        playlistid = Api.get_playlistid()
        item = self._get_playlist_item_direct(playlistid, position)
        if item is None:
            item = self._get_playlist_item_rpc(playlistid, position)

        if not item:
            self.log('Error: no next item found in playlist', 1)
            return None

        if not item.get('title'):
            item['title'] = item.get('label', '')

        self._merge_spotify_hook_properties(item)
        self._normalise_art(item)

        item['trackid'] = get_int(item, 'id')

        self.log('Found next item in playlist', 2)
        return item

    @staticmethod
    def _merge_spotify_hook_properties(item):
        """Use SpotifyKodiConnect skin hook properties when playlist metadata is sparse."""
        item_file = item.get('file') or ''
        spotify_file = get_property('Spotify.NextTrackFile')
        if spotify_file and item_file and spotify_file != item_file:
            return

        if not item.get('title') or not item.get('label'):
            spotify_title = get_property('Spotify.NextTrackTitle')
            if spotify_title:
                if not item.get('title'):
                    item['title'] = spotify_title
                if not item.get('label'):
                    item['label'] = spotify_title
        if not item.get('artist'):
            spotify_artist = get_property('Spotify.NextTrackArtist')
            if spotify_artist:
                item['artist'] = spotify_artist
        if not item.get('album'):
            spotify_album = get_property('Spotify.NextTrackAlbum')
            if spotify_album:
                item['album'] = spotify_album
        if not item.get('duration'):
            spotify_duration = get_property('Spotify.NextTrackDuration')
            if spotify_duration:
                item['duration'] = get_int(spotify_duration, default=0)

        art = item.get('art') or {}
        if not isinstance(art, dict):
            art = {}
        need_thumb = not (art.get('thumb') and art.get('poster') and art.get('icon'))
        need_fanart = not (art.get('fanart') and art.get('landscape'))
        spotify_thumb = None
        if need_thumb:
            spotify_thumb = get_property('Spotify.NextTrackThumb')
            if spotify_thumb:
                for key in ('thumb', 'poster', 'icon'):
                    if not art.get(key):
                        art[key] = spotify_thumb
        if need_fanart:
            spotify_fanart = get_property('Spotify.NextTrackFanart')
            if spotify_fanart and not art.get('fanart'):
                art['fanart'] = spotify_fanart
            if not art.get('landscape'):
                landscape = spotify_fanart
                if not landscape:
                    if spotify_thumb is None:
                        spotify_thumb = get_property('Spotify.NextTrackThumb')
                    landscape = spotify_thumb
                if landscape:
                    art['landscape'] = landscape
        item['art'] = art

    @staticmethod
    def _normalise_art(item):
        art = item.get('art') or {}
        if not isinstance(art, dict):
            art = {}
        fallback = ''
        for key in ('thumb', 'poster', 'icon', 'fanart', 'landscape'):
            if art.get(key):
                fallback = art.get(key)
                break
        if fallback:
            for key in ('thumb', 'poster', 'icon', 'fanart', 'landscape'):
                if not art.get(key):
                    art[key] = fallback
        item['art'] = art

    def play_addon_item(self):
        if self.data.get('play_url'):
            self.log('Playing the next item directly', 2)
            jsonrpc(method='Player.Open', params={'item': {'file': self.data.get('play_url')}})
        else:
            self.log('Sending %s data to add-on to play', 2, self.encoding)
            event(message=self.data.get('id'), data=self.data.get('play_info'), sender='nexttrackprovider', encoding=self.encoding)

    def handle_addon_lookup_of_next_track(self):
        if not self.data:
            return None
        self.log('Returning next track data', 2)
        return self.data.get('next_track')

    def handle_addon_lookup_of_current_track(self):
        if not self.data:
            return None
        self.log('Returning current track data', 2)
        return self.data.get('current_track')

    def _provider_int(self, key):
        value = self.data.get(key)
        if value is None:
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            self.log('Ignoring invalid %s from provider', 1, key)
            return None

    def notification_time(self, total_time=None):
        notification_time = self._provider_int('notification_time')
        if notification_time is not None:
            return max(0, notification_time)

        notification_offset = self._provider_int('notification_offset')
        if total_time and notification_offset is not None:
            return total_time - notification_offset

        return get_setting_int('notificationSeconds', 15, cache=True)
