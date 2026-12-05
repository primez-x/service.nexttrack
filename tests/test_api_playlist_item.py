from __future__ import absolute_import, division, unicode_literals

import json
import sys
import unittest

from test_api_queue import install_mocks


class FakeTag(object):
    def __init__(self, **values):
        self.values = values

    def getTitle(self):
        return self.values.get('title', '')

    def getArtist(self):
        return self.values.get('artist', '')

    def getAlbum(self):
        return self.values.get('album', '')

    def getDuration(self):
        return self.values.get('duration', 0)

    def getDbId(self):
        return self.values.get('dbid', -1)


class FakeListItem(object):
    def __init__(self, tag):
        self.tag = tag
        self.music_tag_reads = 0

    def getPath(self):
        return 'plugin://plugin.audio.ytm4k/?videoId=abc'

    def getLabel(self):
        return 'Song Title'

    def getArt(self, key):
        return 'http://img/t.jpg' if key == 'thumb' else ''

    def getMusicInfoTag(self):
        self.music_tag_reads += 1
        return self.tag


RPC_ITEM = {'label': 'Song Title', 'title': 'Song Title', 'artist': ['Artist X'],
            'album': 'Album Y', 'runtime': 215, 'file': 'plugin://rpc', 'type': 'musicvideo'}


class PlaylistItemLookupTests(unittest.TestCase):
    def setUp(self):
        self.api_module = install_mocks([])
        self.utils = sys.modules['utils']
        self.api = self.api_module.Api()
        self.rpc_methods = []
        self.list_item = None
        self.original_execute = self.utils.executeJSONRPC
        self.original_playlist = self.api_module.PlayList
        self.utils.executeJSONRPC = self.execute
        list_item_holder = self

        class NativePlaylist:
            def __init__(self, _playlistid):
                pass

            def size(self):
                return 2

            def __getitem__(self, _position):
                return list_item_holder.list_item

        self.api_module.PlayList = NativePlaylist
        self.api_module.Api._playlistid_cache = None

    def tearDown(self):
        self.utils.executeJSONRPC = self.original_execute
        self.api_module.PlayList = self.original_playlist
        self.api_module.Api._shared_state.clear()
        self.api_module.Api.clear_caches()

    def execute(self, payload):
        request = json.loads(payload)
        self.rpc_methods.append(request['method'])
        if request['method'] == 'Playlist.GetItems':
            result = {'items': [dict(RPC_ITEM)]}
        else:
            result = {}
        return json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result})

    def test_music_item_with_title_is_read_directly(self):
        self.list_item = FakeListItem(FakeTag(title='Direct Title', artist='Artist X',
                                              album='Album Y', duration=215))
        item = self.api._get_playlist_item_direct(self.api_module.PLAYLIST_MUSIC, 1)
        self.assertEqual((item['title'], item['artist'], item['album'], item['runtime']),
                         ('Direct Title', 'Artist X', 'Album Y', 215))
        self.assertEqual(self.rpc_methods, [])

    def test_video_playlist_item_uses_rpc_without_touching_music_tag(self):
        self.list_item = FakeListItem(FakeTag())
        self.assertIsNone(self.api._get_playlist_item_direct(self.api_module.PLAYLIST_VIDEO, 1))
        self.assertEqual(self.list_item.music_tag_reads, 0)
        item = self.api.get_next_in_playlist(1)
        self.assertEqual((item['artist'], item['album'], item['runtime']), (['Artist X'], 'Album Y', 215))
        self.assertIn('Playlist.GetItems', self.rpc_methods)

    def test_music_item_without_title_uses_rpc(self):
        self.list_item = FakeListItem(FakeTag())
        self.assertIsNone(self.api._get_playlist_item_direct(self.api_module.PLAYLIST_MUSIC, 1))
        self.api_module.Api._playlistid_cache = self.api_module.PLAYLIST_MUSIC
        item = self.api.get_next_in_playlist(1)
        self.assertEqual((item['artist'], item['album'], item['runtime']), (['Artist X'], 'Album Y', 215))
        self.assertIn('Playlist.GetItems', self.rpc_methods)


if __name__ == "__main__":
    unittest.main()
