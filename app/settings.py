"""User settings backed by QSettings (registry HKCU\\Software\\Yolong PDF Reader\\Yolong PDF Reader)."""
from __future__ import annotations

import json
import os
import sys

from PySide6.QtCore import QByteArray, QSettings

from core import ai

MAX_RECENT = 20       # all on the start page; the File menu shows the first 10
MAX_POSITIONS = 100   # files whose last page/zoom is remembered
ORG = APP = "Yolong PDF Reader"
# earlier names (organization = application), newest first: the re-released 1.0.0 ("Yolong PDF") and the
# first, withdrawn 1.0.0 ("YolongPDF"). Values already in the new key win, so the newest old key goes first.
OLD_NAMES = ("Yolong PDF", "YolongPDF")


def _has(files: list[str], path: str) -> bool:
    key = os.path.normcase(path)
    return any(os.path.normcase(p) == key for p in files)


def migrate(new: QSettings, old: QSettings) -> None:
    """Move the settings of an earlier name (old key) to the new key once; values already in the new key (such
    as the language written by the installer) win. The old key is emptied afterwards."""
    keys = old.allKeys()
    if not keys:
        return
    for key in keys:
        if not new.contains(key):
            new.setValue(key, old.value(key))
    old.remove("")
    new.sync()
    old.sync()


def remove_old_key(software: QSettings, org: str) -> None:
    """Delete HKCU\\Software\\<org> once it holds no values: QSettings.remove("") above empties the old
    settings but leaves the keys. An old install still registered there (Capabilities values) keeps it."""
    if org not in software.childGroups():
        return
    software.beginGroup(org)
    empty = not software.allKeys()
    software.endGroup()
    if empty:
        software.remove(org)
        software.sync()
MAX_STAMPS = 6           # recently used stamp pictures


class Settings:
    def __init__(self, ini_path: str | None = None):
        # ini_path: for tests (use an INI file instead of the registry)
        if ini_path:
            self._s = QSettings(ini_path, QSettings.Format.IniFormat)
        else:
            self._s = QSettings(ORG, APP)
            for old in OLD_NAMES:
                migrate(self._s, QSettings(old, old))
            if sys.platform == "win32":
                software = QSettings("HKEY_CURRENT_USER\\Software", QSettings.Format.NativeFormat)
                for old in OLD_NAMES:
                    remove_old_key(software, old)

    # --- Recent files ---
    def recent_files(self) -> list[str]:
        return self._paths("recent_files")

    def _paths(self, key: str) -> list[str]:
        value = self._s.value(key, [])
        if isinstance(value, str):  # a single item comes back as str
            value = [value]
        return [p for p in (value or []) if p]

    def add_recent(self, path: str) -> None:
        path = os.path.abspath(path)
        key = os.path.normcase(path)
        files = [p for p in self.recent_files() if os.path.normcase(p) != key]
        self._s.setValue("recent_files", [path] + files[:MAX_RECENT - 1])

    def remove_recent(self, path: str) -> None:
        key = os.path.normcase(path)
        self._s.setValue("recent_files",
                         [p for p in self.recent_files() if os.path.normcase(p) != key])

    def clear_recent(self) -> None:
        self._s.setValue("recent_files", [])

    # --- Pinned files (top of the start page, in the user's order; kept by Clear List) ---
    def pinned_files(self) -> list[str]:
        return self._paths("pinned_files")

    def pin(self, path: str) -> None:
        """Add path below the files already pinned."""
        if not _has(self.pinned_files(), path):
            self._s.setValue("pinned_files", self.pinned_files() + [path])

    def unpin(self, path: str) -> None:
        """Back to the recent files: to the top if it had left that list, so it doesn't vanish."""
        key = os.path.normcase(path)
        self._s.setValue("pinned_files", [p for p in self.pinned_files() if os.path.normcase(p) != key])
        if not _has(self.recent_files(), path):
            self.add_recent(path)

    def move_pinned(self, path: str, index: int) -> None:
        """Put a pinned file at position index among the pinned ones."""
        key = os.path.normcase(path)
        files = self.pinned_files()
        rest = [p for p in files if os.path.normcase(p) != key]
        if len(rest) < len(files):
            rest.insert(max(0, index), path)
            self._s.setValue("pinned_files", rest)

    # --- Last position per file (page, and the zoom if it was set by hand; 0 = a fit mode) ---
    def _positions(self) -> list:
        try:
            value = json.loads(str(self._s.value("positions", "[]")))
        except ValueError:
            return []
        return [e for e in value if isinstance(e, list) and len(e) == 3] if isinstance(value, list) else []

    def open_new_window(self) -> bool:
        """View > Open Files In: False = the running window (default), True = a new window."""
        return self._bool("view/open_new_window", False)

    def set_open_new_window(self, on: bool) -> None:
        self._s.setValue("view/open_new_window", bool(on))

    def remember_page(self) -> bool:
        """View > Remember Last Page (off by default)."""
        return self._bool("view/remember_page", False)

    def set_remember_page(self, on: bool) -> None:
        self._s.setValue("view/remember_page", bool(on))

    def position(self, path: str) -> tuple[int, float] | None:
        """(page, zoom) where the file was closed last time, or None."""
        key = os.path.normcase(os.path.abspath(path))
        for p, page, zoom in self._positions():
            if os.path.normcase(str(p)) == key:
                try:
                    return max(0, int(page)), max(0.0, float(zoom))
                except (TypeError, ValueError):
                    return None
        return None

    def set_position(self, path: str, page: int, zoom: float = 0.0) -> None:
        path = os.path.abspath(path)
        key = os.path.normcase(path)
        rest = [e for e in self._positions() if os.path.normcase(str(e[0])) != key]
        entries = [[path, int(page), round(float(zoom), 4)]] + rest[:MAX_POSITIONS - 1]
        self._s.setValue("positions", json.dumps(entries, ensure_ascii=False))

    # --- Window state ---
    def geometry(self) -> QByteArray | None:
        return self._s.value("window/geometry")

    def set_geometry(self, data: QByteArray) -> None:
        self._s.setValue("window/geometry", data)

    def fit_mode(self) -> str:
        return str(self._s.value("view/fit_mode", "width"))

    def set_fit_mode(self, mode: str) -> None:
        self._s.setValue("view/fit_mode", mode)

    def last_dir(self) -> str:
        return str(self._s.value("last_dir", ""))

    def set_last_dir(self, path: str) -> None:
        self._s.setValue("last_dir", path)

    def view_mode(self) -> str:
        return str(self._s.value("view/mode", "continuous"))

    def set_view_mode(self, mode: str) -> None:
        self._s.setValue("view/mode", mode)

    def _bool(self, key: str, default: bool) -> bool:
        return str(self._s.value(key, default)).lower() in ("true", "1")

    def cover(self) -> bool:
        return self._bool("view/cover", True)

    def set_cover(self, on: bool) -> None:
        self._s.setValue("view/cover", on)

    def side_panel(self) -> bool:
        return self._bool("view/side_panel", True)

    def set_side_panel(self, on: bool) -> None:
        self._s.setValue("view/side_panel", on)

    def night(self) -> bool:
        return self._bool("view/night", False)

    def set_night(self, on: bool) -> None:
        self._s.setValue("view/night", bool(on))

    def capture_save(self) -> bool:
        """Page captures: also save a PNG file (off: clipboard only)."""
        return self._bool("capture/save", False)

    def set_capture_save(self, on: bool) -> None:
        self._s.setValue("capture/save", bool(on))

    def watermark(self) -> dict:
        """Last watermark settings (text, size, color, opacity, angle); {} if none or unreadable."""
        try:
            d = json.loads(str(self._s.value("annot/watermark", "") or "{}"))
        except ValueError:
            return {}
        return d if isinstance(d, dict) else {}

    def set_watermark(self, spec: dict) -> None:
        self._s.setValue("annot/watermark", json.dumps(spec, ensure_ascii=False))

    def ai(self) -> dict:
        """Ask AI: last service, task and languages, and the tasks confirmed once; {} if none or unreadable.
        Questions and document text are never stored."""
        try:
            d = json.loads(str(self._s.value("ai/last", "") or "{}"))
        except ValueError:
            return {}
        return d if isinstance(d, dict) else {}

    def set_ai(self, spec: dict) -> None:
        self._s.setValue("ai/last", json.dumps(spec, ensure_ascii=False))

    def ai_autopaste(self) -> bool:
        return self._bool("ai/autopaste", True)

    def set_ai_autopaste(self, on: bool) -> None:
        self._s.setValue("ai/autopaste", bool(on))

    def ai_services(self) -> list[tuple[str, str]]:
        """AI sites (name, address): the user's list, else the defaults."""
        try:
            rows = json.loads(str(self._s.value("ai/services", "") or "[]"))
        except ValueError:
            rows = []
        return ai.clean_services(rows)

    def set_ai_services(self, services) -> None:
        self._s.setValue("ai/services", json.dumps([list(s) for s in services], ensure_ascii=False))

    def menu_bar(self) -> bool:
        return self._bool("view/menu_bar", False)

    def set_menu_bar(self, on: bool) -> None:
        self._s.setValue("view/menu_bar", on)

    def status_bar(self) -> bool:
        return self._bool("view/status_bar", False)

    def set_status_bar(self, on: bool) -> None:
        self._s.setValue("view/status_bar", on)

    def side_tab(self) -> int:
        return int(self._s.value("view/side_tab", 0))

    def set_side_tab(self, index: int) -> None:
        self._s.setValue("view/side_tab", index)

    # --- Highlighter ---
    def highlight_color(self) -> str:
        return str(self._s.value("annot/highlight_color", ""))

    def set_highlight_color(self, name: str) -> None:
        self._s.setValue("annot/highlight_color", name)

    def line_color(self) -> str:
        """Color of underlines and strikeouts."""
        return str(self._s.value("annot/line_color", ""))

    def set_line_color(self, name: str) -> None:
        self._s.setValue("annot/line_color", name)

    def mark_kind(self) -> str:
        """What the highlighter button does: "highlight", "underline" or "strikeout"."""
        return str(self._s.value("annot/mark_kind", ""))

    def set_mark_kind(self, kind: str) -> None:
        self._s.setValue("annot/mark_kind", kind)

    # --- Pen ---
    def pen(self) -> tuple[str, str]:
        """(color name, width name) of the pen."""
        return str(self._s.value("annot/pen_color", "")), str(self._s.value("annot/pen_width", ""))

    def set_pen(self, color: str, width: str) -> None:
        self._s.setValue("annot/pen_color", color)
        self._s.setValue("annot/pen_width", width)

    # --- Stamps ---
    def stamps(self) -> list[tuple[str, float]]:
        """Recently used stamp pictures: (path, longer side in points), newest first. Only the paths are kept."""
        try:
            found = json.loads(str(self._s.value("annot/stamps", "") or "[]"))
            return [(str(p), float(side)) for p, side in found]
        except (ValueError, TypeError):
            return []

    def add_stamp(self, path: str, side: float) -> None:
        """Put path first (also to store a new size)."""
        key = os.path.normcase(path)
        rest = [(p, s) for p, s in self.stamps() if os.path.normcase(p) != key]
        self._s.setValue("annot/stamps", json.dumps([(path, side)] + rest[:MAX_STAMPS - 1], ensure_ascii=False))

    def stamp_clear(self) -> bool:
        """Make the white background of stamp pictures transparent."""
        return str(self._s.value("annot/stamp_clear", "true")).lower() != "false"

    def set_stamp_clear(self, on: bool) -> None:
        self._s.setValue("annot/stamp_clear", bool(on))

    # --- Text notes ---
    def text_color(self) -> str:
        return str(self._s.value("annot/text_color", ""))

    def set_text_color(self, name: str) -> None:
        self._s.setValue("annot/text_color", name)

    def text_size(self) -> int:
        try:
            return int(self._s.value("annot/text_size", 0))
        except (TypeError, ValueError):
            return 0

    def set_text_size(self, size: int) -> None:
        self._s.setValue("annot/text_size", int(size))

    # --- Certificate security: the last .pfx/.p12 file used to open a file (never its password) ---
    def cert_path(self) -> str:
        return str(self._s.value("cert/pfx", ""))

    def set_cert_path(self, path: str) -> None:
        self._s.setValue("cert/pfx", path)

    def cert_remember(self) -> bool:
        """The certificate dialog's "remember in Windows" checkbox (default on)."""
        return self._s.value("cert/remember", True, type=bool)

    def set_cert_remember(self, on: bool) -> None:
        self._s.setValue("cert/remember", bool(on))

    def recipients(self) -> dict:
        """Last File > Encrypt with Certificates choices (certificate paths, permissions; never a password)."""
        try:
            d = json.loads(str(self._s.value("cert/recipients", "") or "{}"))
        except ValueError:
            return {}
        return d if isinstance(d, dict) else {}

    def set_recipients(self, spec: dict) -> None:
        spec = {k: v for k, v in spec.items() if k != "own_pw"}
        self._s.setValue("cert/recipients", json.dumps(spec, ensure_ascii=False))

    # --- Language ("" = follow the system locale) ---
    def language(self) -> str:
        return str(self._s.value("language", ""))

    def set_language(self, lang: str) -> None:
        self._s.setValue("language", lang)


def system_language() -> str:
    """The supported language of the system locale (core.i18n.match_locale), otherwise 'en'."""
    from PySide6.QtCore import QLocale
    from core.i18n import match_locale
    loc = QLocale.system()
    name = loc.name()                     # e.g. "zh_TW"; Traditional Chinese may also show up as the script
    if loc.script() == QLocale.Script.TraditionalChineseScript and name.startswith("zh"):
        return "zh_TW"
    return match_locale(name)
