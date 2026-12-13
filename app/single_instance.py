"""One running instance per user: a second start hands its files to the first window and exits.

Windows named pipe from the standard library (multiprocessing.connection, AF_PIPE), so no extra Qt module
(QtNetwork) has to be bundled. The first instance listens on a per-user pipe; a later start connects, sends the
file paths as JSON (not pickle: nothing received is ever executed) and quits before any window is created.
The pipe is created with FILE_FLAG_FIRST_PIPE_INSTANCE, so of two programs started at the same moment only one
becomes the server; the other then connects to it. Qt-free: the server calls a callback on its own thread.
"""
from __future__ import annotations

import getpass
import json
import os
import re
import threading

ASFW_ANY = -1


def address(name: str = "YolongPDFReader") -> str:
    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    return r"\\.\pipe\{}-{}".format(name, re.sub(r"[^\w.-]", "_", user))


def send(paths, addr: str | None = None) -> bool:
    """Hand paths to a running instance. Returns False if none is running."""
    from multiprocessing.connection import Client
    try:
        conn = Client(addr or address(), family="AF_PIPE")
    except OSError:
        return False
    try:
        if os.name == "nt":      # let the running window come to the front (Windows only allows that if we say so)
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(ASFW_ANY)
        conn.send_bytes(json.dumps([os.path.abspath(p) for p in paths]).encode("utf-8"))
        return True
    except OSError:
        return False
    finally:
        conn.close()


class Server:
    """Listens for later starts; on_paths(list[str]) runs on the listening thread (empty list: no files)."""

    def __init__(self, on_paths, addr: str | None = None):
        from multiprocessing.connection import Listener
        self._listener = Listener(addr or address(), family="AF_PIPE")    # OSError if another instance has it
        self._on_paths = on_paths
        self._closed = False
        threading.Thread(target=self._loop, name="single-instance", daemon=True).start()

    def _loop(self) -> None:
        while not self._closed:
            try:
                conn = self._listener.accept()
            except OSError:
                if self._closed:
                    return
                continue
            try:
                paths = json.loads(conn.recv_bytes(64 * 1024).decode("utf-8"))
                if isinstance(paths, list) and all(isinstance(p, str) for p in paths):
                    self._on_paths(paths)
            except (OSError, EOFError, ValueError):
                pass
            finally:
                conn.close()

    def close(self) -> None:
        self._closed = True
        try:
            self._listener.close()
        except OSError:
            pass


def claim(paths, on_paths, addr: str | None = None):
    """Called at startup. Returns None if a running instance took the paths (this process should exit),
    otherwise a Server (or False if listening failed; then this instance just runs on its own)."""
    if send(paths, addr):
        return None
    try:
        return Server(on_paths, addr)
    except OSError:                  # another instance became the server a moment ago
        return None if send(paths, addr) else False
