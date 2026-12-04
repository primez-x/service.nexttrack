# -*- coding: utf-8 -*-
# GNU General Public License v2.0 (see COPYING or https://www.gnu.org/licenses/gpl-2.0.txt)

from __future__ import absolute_import, division, unicode_literals
import os
from datetime import datetime, timedelta
import xbmc
import xbmcgui
import xbmcvfs
from statichelper import from_unicode
from utils import addon_path, clear_property, get_property, localize, localize_time, set_property

PROP_PREFIX = 'NextTrack.'

# Home window properties published for skins (Window(Home).Property(NextTrack.*))
PROPERTY_KEYS = ('IsVisible', 'Available', 'title', 'artist', 'album', 'thumb',
                 'fanart', 'landscape', 'clearart', 'clearlogo', 'poster', 'year',
                 'rating', 'playcount', 'runtime', 'remaining', 'endtime',
                 'progress', 'file', 'label', 'source', 'trackid')
DIALOG_PROPERTY = 'service.nexttrack.dialog'
_SKIN_SUPPORT = {}
_PUBLISHED_KEYS = set()
OWN_OVERLAY_SKINS = frozenset({'skin.starlight'})

# Kodi action IDs (xbmcgui.ACTION_* / Kodi's ActionIDs.h) and the action names
# Kodi's ActionTranslator accepts in Action(<name>,<window>).  Numeric
# fallbacks are used when xbmcgui does not expose a constant.
# ACTION_FORWARD (16) and ACTION_REWIND (17) have no translator name and
# mouse actions (100+) cannot be replayed via Action(), so they are omitted.
_ACTION_NAMES = (
    ('ACTION_MOVE_LEFT', 1, 'Left'),
    ('ACTION_MOVE_RIGHT', 2, 'Right'),
    ('ACTION_MOVE_UP', 3, 'Up'),
    ('ACTION_MOVE_DOWN', 4, 'Down'),
    ('ACTION_PAGE_UP', 5, 'PageUp'),
    ('ACTION_PAGE_DOWN', 6, 'PageDown'),
    ('ACTION_SELECT_ITEM', 7, 'Select'),
    ('ACTION_HIGHLIGHT_ITEM', 8, 'Highlight'),
    ('ACTION_PARENT_DIR', 9, 'ParentFolder'),
    ('ACTION_PREVIOUS_MENU', 10, 'PreviousMenu'),
    ('ACTION_SHOW_INFO', 11, 'Info'),
    ('ACTION_PAUSE', 12, 'Pause'),
    ('ACTION_STOP', 13, 'Stop'),
    ('ACTION_NEXT_ITEM', 14, 'SkipNext'),
    ('ACTION_PREV_ITEM', 15, 'SkipPrevious'),
    ('ACTION_SHOW_GUI', 18, 'FullScreen'),
    ('ACTION_ASPECT_RATIO', 19, 'AspectRatio'),
    ('ACTION_STEP_FORWARD', 20, 'StepForward'),
    ('ACTION_STEP_BACK', 21, 'StepBack'),
    ('ACTION_BIG_STEP_FORWARD', 22, 'BigStepForward'),
    ('ACTION_BIG_STEP_BACK', 23, 'BigStepBack'),
    ('ACTION_SHOW_OSD', 24, 'OSD'),
    ('ACTION_SHOW_SUBTITLES', 25, 'ShowSubtitles'),
    ('ACTION_NEXT_SUBTITLE', 26, 'NextSubtitle'),
    ('ACTION_NEXT_PICTURE', 28, 'NextPicture'),
    ('ACTION_PREV_PICTURE', 29, 'PreviousPicture'),
    ('ACTION_SHOW_PLAYLIST', 33, 'Playlist'),
    ('REMOTE_0', 58, 'Number0'),
    ('REMOTE_1', 59, 'Number1'),
    ('REMOTE_2', 60, 'Number2'),
    ('REMOTE_3', 61, 'Number3'),
    ('REMOTE_4', 62, 'Number4'),
    ('REMOTE_5', 63, 'Number5'),
    ('REMOTE_6', 64, 'Number6'),
    ('REMOTE_7', 65, 'Number7'),
    ('REMOTE_8', 66, 'Number8'),
    ('REMOTE_9', 67, 'Number9'),
    ('ACTION_PLAYER_FORWARD', 77, 'FastForward'),
    ('ACTION_PLAYER_REWIND', 78, 'Rewind'),
    ('ACTION_PLAYER_PLAY', 79, 'Play'),
    ('ACTION_TAKE_SCREENSHOT', 85, 'Screenshot'),
    ('ACTION_VOLUME_UP', 88, 'VolumeUp'),
    ('ACTION_VOLUME_DOWN', 89, 'VolumeDown'),
    ('ACTION_MUTE', 91, 'Mute'),
    ('ACTION_NAV_BACK', 92, 'Back'),
    ('ACTION_CHAPTER_OR_BIG_STEP_FORWARD', 97, 'ChapterOrBigStepForward'),
    ('ACTION_CHAPTER_OR_BIG_STEP_BACK', 98, 'ChapterOrBigStepBack'),
    ('ACTION_CONTEXT_MENU', 117, 'ContextMenu'),
    ('ACTION_SHOW_OSD_TIME', 123, 'ShowTime'),
    ('ACTION_ENTER', 135, 'Enter'),
    ('ACTION_PLAYER_PLAYPAUSE', 229, 'PlayPause'),
)

ACTION_ID_TO_NAME = dict(
    (getattr(xbmcgui, const, fallback), name) for const, fallback, name in _ACTION_NAMES
)


def skin_owns_overlay():
    """Return True when the active skin draws a native overlay without NextTrack properties."""
    skin_dir = xbmcvfs.translatePath('special://skin/')
    return os.path.basename(os.path.normpath(skin_dir)) in OWN_OVERLAY_SKINS


def _set_home_property(full_key, value):
    """Set a non-empty Home property; clear an empty value only if published."""
    text = '' if value is None else from_unicode(str(value))
    if text:
        set_property(full_key, text)
        _PUBLISHED_KEYS.add(full_key)
    elif full_key in _PUBLISHED_KEYS:
        clear_property(full_key)
        _PUBLISHED_KEYS.discard(full_key)


def clear_properties(force_all=False):
    """Clear published Next Track Home window properties, or sweep all keys when needed."""
    if force_all:
        _PUBLISHED_KEYS.clear()
        clear_property(DIALOG_PROPERTY)
        for key in PROPERTY_KEYS:
            clear_property(PROP_PREFIX + key)
        return
    if _PUBLISHED_KEYS:
        keys = tuple(_PUBLISHED_KEYS)
        _PUBLISHED_KEYS.clear()
        for full_key in keys:
            clear_property(full_key)
        return
    if (get_property(PROP_PREFIX + 'IsVisible')
            or get_property(PROP_PREFIX + 'Available')
            or get_property(DIALOG_PROPERTY)):
        clear_property(DIALOG_PROPERTY)
        for key in PROPERTY_KEYS:
            clear_property(PROP_PREFIX + key)


def _join_artist(value):
    if isinstance(value, list):
        return ', '.join([from_unicode(str(item)) for item in value if item])
    return value or ''


def _art_value(art, *keys):
    if not isinstance(art, dict):
        return ''
    for key in keys:
        value = art.get(key)
        if value:
            return value
    return ''


class NextTrackDialog(xbmcgui.WindowXMLDialog):
    """Non-modal standalone overlay for skins without native Next Track support.

    Shown via show() (non-blocking).  Properties are set directly on the window
    so the XML can reference them as Window.Property(*) without any skin dependency.
    """

    def __init__(self, *args, **kwargs):
        pass  # Kodi initialises the C++ WindowXMLDialog via __new__ using the
              # args passed at instantiation time; do not forward here.
        self._underlying_window_id = None
        self._underlying_dialog_id = None
        self._last_remaining = None

    def set_underlying_window_id(self, window_id, dialog_id=None):
        """Store the window ID of the underlying window for action dispatch."""
        self._underlying_window_id = window_id
        self._underlying_dialog_id = dialog_id

    def set_item(self, item, remaining=None):
        """Populate artwork and metadata properties before show()."""
        art = item.get('art', {}) or {}
        self.setProperty('thumb', _art_value(art, 'thumb', 'poster', 'icon', 'fanart', 'landscape'))
        self.setProperty('artist', _join_artist(item.get('artist', '')))
        self.setProperty('title', item.get('title', '') or item.get('label', ''))
        self.setProperty('album', item.get('album', ''))
        if remaining is not None:
            remaining_int = int(max(0, remaining))
            self._last_remaining = remaining_int
            self.setProperty('remaining', from_unicode('%02d' % remaining_int))

    def onAction(self, action):
        """Forward input to the underlying window so this overlay stays passive."""
        action_id = action.getId()
        xbmc.log('[nexttrack] onAction: id=%d' % action_id, xbmc.LOGDEBUG)
        if action_id in (xbmcgui.ACTION_NAV_BACK, xbmcgui.ACTION_PREVIOUS_MENU):
            action_name = ACTION_ID_TO_NAME.get(action_id)
            target_window_id = self._underlying_dialog_id or self._underlying_window_id
            if action_name and target_window_id is not None:
                xbmc.executebuiltin('Action(%s,%d)' % (action_name, target_window_id))
            elif action_name:
                xbmc.executebuiltin('Action(%s)' % action_name)
        elif self._underlying_window_id is not None:
            # Convert numeric action ID to action name for executebuiltin
            action_name = ACTION_ID_TO_NAME.get(action_id)
            if action_name:
                # Dispatch directly to the underlying window by ID using action name
                xbmc.executebuiltin('Action(%s,%d)' % (action_name, self._underlying_dialog_id or self._underlying_window_id))
            else:
                # Input we cannot forward (FF/RW, mouse, ...): get out of
                # the way instead of swallowing it for the whole countdown
                self.close()

    def update_display(self, percent=None, remaining=None, endtime=None):  # pylint: disable=unused-argument
        """Update the countdown label when the displayed second changes."""
        if remaining is not None:
            remaining_int = int(max(0, remaining))
            if remaining_int != self._last_remaining:
                self._last_remaining = remaining_int
                self.setProperty('remaining', from_unicode('%02d' % remaining_int))


class NextTrack:
    """Non-blocking next-track overlay driven by Home window properties.

    For skins with native Next Track support (detected by the presence of
    script-nexttrack-nexttrack.xml in the skin's resolution directory, e.g.
    Arctic Fuse 3) the skin renders the overlay itself from the
    Window(Home).Property(NextTrack.*) values we set here.

    For all other skins a standalone NextTrackDialog is opened via show()
    (non-modal) and driven directly via Python property/control updates.
    """

    def __init__(self):
        self.item = None
        self.cancel = False
        self.progress_step_size = 0
        self.current_progress_percent = 100
        self._last_progress = None
        self._last_remaining = None
        self._last_endtime = None
        self._last_endtime_minute = None
        self._dialog = None
        self.source = ''

    def set_item(self, item):
        self.item = item

    def set_progress_step_size(self, progress_step_size):
        self.progress_step_size = progress_step_size

    def set_source(self, source):
        self.source = source or ''

    def show(self, remaining=None):
        """Publish track info and show the overlay."""
        self._set_info()
        self._last_progress = 100
        _set_home_property(PROP_PREFIX + 'progress', '100')
        remaining_int = None
        if remaining is not None:
            remaining_int = int(max(0, remaining))
            self._last_remaining = remaining_int
            _set_home_property(PROP_PREFIX + 'remaining', from_unicode('%02d' % remaining_int))
        _set_home_property(PROP_PREFIX + 'IsVisible', 'true')
        _set_home_property(DIALOG_PROPERTY, 'true')

        # Open the standalone dialog for skins that don't provide their own overlay
        if not self._skin_has_nexttrack_support():
            if self._interactive_osd_visible():
                self._show_passive_notification()
                return
            try:
                self._dialog = NextTrackDialog(
                    'script-nexttrack-nexttrack.xml', addon_path(), 'default', '1080i'
                )
                self._dialog.set_item(self.item or {}, remaining=remaining_int)
                self._dialog.set_underlying_window_id(
                    xbmcgui.getCurrentWindowId(),
                    self._current_dialog_id(),
                )
                self._dialog.show()
            except Exception as e:  # pylint: disable=broad-except
                import xbmc as _xbmc
                _xbmc.log('[service.nexttrack] NextTrackDialog show() failed: %s' % e, _xbmc.LOGINFO)
                self._dialog = None

    def maybe_demote_for_osd(self):
        """Demote to a passive toast if an interactive OSD just opened."""
        if self._dialog and self._interactive_osd_visible():
            return self.demote_to_passive()
        return False

    def demote_to_passive(self):
        """Close the standalone dialog and fall back to a toast.

        Used when the user opens an interactive OSD during the countdown:
        the dialog would otherwise keep focus and swallow input it cannot
        forward (FF/RW, mouse) for the rest of the countdown.
        """
        if not self._dialog:
            return False
        dialog, self._dialog = self._dialog, None
        try:
            dialog.close()
        except Exception:  # pylint: disable=broad-except
            pass
        self._show_passive_notification()
        return True

    def close(self):
        """Clear all properties and close the overlay."""
        dialog, self._dialog = self._dialog, None
        try:
            if dialog:
                dialog.close()
        finally:
            clear_properties()

    def _set_info(self):
        item = self.item or {}

        art = item.get('art', {}) or {}
        _set_home_property(PROP_PREFIX + 'fanart', _art_value(art, 'fanart', 'landscape', 'thumb', 'poster', 'icon'))
        _set_home_property(PROP_PREFIX + 'landscape', _art_value(art, 'landscape', 'fanart', 'thumb', 'poster', 'icon'))
        _set_home_property(PROP_PREFIX + 'clearart', art.get('clearart', ''))
        _set_home_property(PROP_PREFIX + 'clearlogo', art.get('clearlogo', ''))
        _set_home_property(PROP_PREFIX + 'poster', _art_value(art, 'poster', 'thumb', 'icon', 'fanart', 'landscape'))
        _set_home_property(PROP_PREFIX + 'thumb', _art_value(art, 'thumb', 'poster', 'icon', 'fanart', 'landscape'))

        title = item.get('title', '') or item.get('label', '')
        artist = _join_artist(item.get('artist', ''))
        album = item.get('album', '')

        _set_home_property(PROP_PREFIX + 'artist', artist)
        _set_home_property(PROP_PREFIX + 'album', album)
        _set_home_property(PROP_PREFIX + 'title', title)
        _set_home_property(PROP_PREFIX + 'label', item.get('label', '') or title)
        _set_home_property(PROP_PREFIX + 'file', item.get('file', ''))
        _set_home_property(PROP_PREFIX + 'source', self.source)
        _set_home_property(PROP_PREFIX + 'trackid', item.get('trackid', '') or item.get('id', ''))
        _set_home_property(PROP_PREFIX + 'Available', 'true')

        year = item.get('year') or ''
        _set_home_property(PROP_PREFIX + 'year', year)

        rating_val = item.get('rating')
        if rating_val is None:
            rating = ''
        else:
            try:
                rating = str(round(float(rating_val), 1))
            except (TypeError, ValueError):
                rating = from_unicode('%s' % rating_val)
        _set_home_property(PROP_PREFIX + 'rating', rating)

        _set_home_property(PROP_PREFIX + 'playcount', item.get('playcount', 0))

        runtime = item.get('runtime') or item.get('duration') or 0
        _set_home_property(PROP_PREFIX + 'runtime', runtime)

    def update_progress_control(self, remaining=None, runtime=None, period=None):
        if remaining is not None and period:
            # From the real time left, so slow ticks don't make the ring drift
            self.current_progress_percent = min(100.0, max(0.0, 100.0 * remaining / period))
        else:
            self.current_progress_percent = max(0, self.current_progress_percent - self.progress_step_size)
        percent = int(self.current_progress_percent)
        if percent != self._last_progress:
            self._last_progress = percent
            _set_home_property(PROP_PREFIX + 'progress', str(percent))

        remaining_int = None
        remaining_changed = False
        if remaining is not None:
            remaining_int = int(max(0, remaining))
            if remaining_int != self._last_remaining:
                self._last_remaining = remaining_int
                remaining_changed = True
                _set_home_property(PROP_PREFIX + 'remaining', from_unicode('%02d' % remaining_int))

        if runtime is not None:
            now = datetime.now()
            current_minute = (now.year, now.month, now.day, now.hour, now.minute)
            if (self._last_endtime is None
                    or remaining_changed
                    or current_minute != self._last_endtime_minute):
                self._last_endtime_minute = current_minute
                endtime_str = from_unicode(localize_time(now + timedelta(seconds=runtime)))
                if endtime_str != self._last_endtime:
                    self._last_endtime = endtime_str
                    _set_home_property(PROP_PREFIX + 'endtime', endtime_str)

        if self._dialog and remaining_changed:
            self._dialog.update_display(remaining=remaining_int)

    def set_cancel(self, cancel):
        self.cancel = cancel

    def is_cancel(self):
        return self.cancel

    @staticmethod
    def _skin_has_nexttrack_support():
        """Return True if the active skin provides its own Next Track overlay.

        Checks for script-nexttrack-nexttrack.xml in the skin's resolution
        directories.  Present in Arctic Fuse 3 and any skin with native support.
        When found we skip the standalone dialog since the skin renders the overlay
        itself from Window(Home).Property(NextTrack.*) values.
        Starlight draws its own Up next pill from script.starlight, so this
        service must add no dialog or toast there either.
        """
        skin_dir = xbmcvfs.translatePath('special://skin/')
        if skin_dir not in _SKIN_SUPPORT:
            _SKIN_SUPPORT[skin_dir] = os.path.basename(os.path.normpath(skin_dir)) in OWN_OVERLAY_SKINS or any(
                os.path.exists(os.path.join(skin_dir, res_dir, 'script-nexttrack-nexttrack.xml'))
                for res_dir in ('xml', '1080i', '1080p', '720p', '720i')
            )
        return _SKIN_SUPPORT[skin_dir]

    @staticmethod
    def _current_dialog_id():
        try:
            dialog_id = xbmcgui.getCurrentWindowDialogId()
        except AttributeError:
            return None
        return dialog_id if dialog_id and dialog_id > 0 else None

    @staticmethod
    def _interactive_osd_visible():
        return xbmc.getCondVisibility(
            'Window.IsVisible(musicosd) | Window.IsVisible(videoosd) | '
            'Window.IsVisible(DialogSeekBar.xml)'
        )

    def _show_passive_notification(self):
        item = self.item or {}
        art = item.get('art', {}) or {}
        title = item.get('title', '') or item.get('label', '') or localize(30049)
        artist = _join_artist(item.get('artist', ''))
        if artist and title:
            message = '%s - %s' % (artist, title)
        else:
            message = artist or item.get('album', '') or title
        icon = _art_value(art, 'thumb', 'poster', 'icon', 'fanart', 'landscape')
        xbmcgui.Dialog().notification(
            localize(30008),
            from_unicode(message),
            icon,
            5000,
            sound=False
        )
