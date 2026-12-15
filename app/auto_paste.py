"""Ask AI (session 17): press Ctrl+V for the user once the AI site is open in the browser.

The document text must not end up in another window, so the key is sent only while the window in front is a web
browser whose title names the AI service, has been the same (window and title) for SETTLE_S, no key or mouse button
is held down and the clipboard still holds our text. Ctrl+A comes first (one poll earlier, so the page's editor has
taken the selection): the sites bring back text that was typed or pasted but not sent, and the new prompt would be
added to it; pasting over the selection replaces it. Enter is never pressed: the user checks the text and sends it.
Windows only, ctypes only.
"""
from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, QTimer, Signal

SETTLE_S = 3.0        # the page has its title before its text box is ready
TIMEOUT_S = 25.0      # then the main window's notice asks for Ctrl+V
POLL_MS = 200
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "whale.exe", "brave.exe", "opera.exe", "vivaldi.exe",
            "chromium.exe", "arc.exe", "librewolf.exe", "waterfox.exe"}
LOGIN = ("sign in", "log in", "login", "로그인")        # titles of sign-in pages: nothing to paste into

VK_LBUTTON, VK_RBUTTON, VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN, VK_A, VK_V = (
    0x01, 0x02, 0x10, 0x11, 0x12, 0x5B, 0x5C, 0x41, 0x56)
KEYEVENTF_KEYUP = 2


class _KeyInput(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class _MouseInput(ctypes.Structure):       # the largest member: gives INPUT its real size
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class _Union(ctypes.Union):
    _fields_ = [("ki", _KeyInput), ("mi", _MouseInput)]


class _Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _Union)]


def _user32():
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetForegroundWindow.restype = wintypes.HWND
    u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u.GetAsyncKeyState.restype = ctypes.c_short
    u.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int]
    return u


def foreground() -> tuple[int, str, str]:
    """(handle, title, exe name in lower case) of the window in front; (0, "", "") if there is none."""
    u = _user32()
    hwnd = u.GetForegroundWindow()
    if not hwnd:
        return 0, "", ""
    title = ctypes.create_unicode_buffer(512)
    u.GetWindowTextW(hwnd, title, 512)
    pid = wintypes.DWORD()
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                             ctypes.POINTER(wintypes.DWORD)]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    exe = ""
    handle = k.OpenProcess(0x1000, False, pid.value)      # PROCESS_QUERY_LIMITED_INFORMATION
    if handle:
        buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        if k.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            exe = os.path.basename(buf.value).lower()
        k.CloseHandle(handle)
    return int(hwnd), title.value, exe


def keys_down() -> bool:
    u = _user32()
    return any(u.GetAsyncKeyState(vk) & 0x8000 for vk in
               (VK_LBUTTON, VK_RBUTTON, VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN))


def send_ctrl(vk: int) -> bool:
    """Ctrl + the key vk to the window in front."""
    u = _user32()
    keys = ((VK_CONTROL, 0), (vk, 0), (vk, KEYEVENTF_KEYUP), (VK_CONTROL, KEYEVENTF_KEYUP))
    events = (_Input * len(keys))()
    for e, (key, flags) in zip(events, keys):
        e.type = 1                                        # INPUT_KEYBOARD
        e.u.ki = _KeyInput(key, u.MapVirtualKeyW(key, 0), flags, 0, 0)
    return u.SendInput(len(keys), events, ctypes.sizeof(_Input)) == len(keys)


def title_words(service: str, url: str) -> set[str]:
    """Words of which the browser's title must contain one: the service's name or its site ("perplexity")."""
    labels = (urlsplit(url).hostname or "").split(".")
    site = labels[-2] if len(labels) > 1 else labels[0]
    return {w for w in (service.strip().lower(), site.lower()) if len(w) > 1}


class AutoPaste(QObject):
    """One attempt at a time. finished(True) after Ctrl+V was sent, finished(False) when it gave up."""
    finished = Signal(bool)

    def __init__(self, parent=None, clock=time.monotonic):
        super().__init__(parent)
        self.foreground, self.keys_down, self.send_ctrl = foreground, keys_down, send_ctrl   # replaced in tests
        self._clock = clock
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self.poll)

    def start(self, service: str, url: str, still_ours) -> None:
        """still_ours(): the clipboard still holds our text."""
        self._words, self._still_ours = title_words(service, url), still_ours
        self._deadline = self._clock() + TIMEOUT_S
        self._seen, self._since, self._selected = None, 0.0, False
        self._timer.start()

    def active(self) -> bool:
        return self._timer.isActive()

    def cancel(self) -> None:
        self._timer.stop()

    def _end(self, ok: bool) -> None:
        self._timer.stop()
        self.finished.emit(ok)

    def _fits(self, title: str, exe: str) -> bool:
        t = title.lower()
        return exe in BROWSERS and any(w in t for w in self._words) and not any(w in t for w in LOGIN)

    def poll(self) -> None:
        now = self._clock()
        if now > self._deadline or not self._still_ours():
            return self._end(False)
        hwnd, title, exe = self.foreground()
        if not self._fits(title, exe):
            self._seen, self._selected = None, False
        elif self._seen != (hwnd, title):
            self._seen, self._since, self._selected = (hwnd, title), now, False
        elif now - self._since >= SETTLE_S and not self.keys_down():
            if self._selected:
                self._end(self.send_ctrl(VK_V))
            else:
                self._selected = True
                self.send_ctrl(VK_A)
