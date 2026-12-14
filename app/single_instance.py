"""Hand files to the running program instead of starting it again.

Every running instance listens on its own named pipe, `\\\\.\\pipe\\YolongPDFReader-<user>-<pid>` (standard
library multiprocessing.connection, AF_PIPE: no QtNetwork module to bundle). A new start (claim()):
  1. asks every running instance which of its files it already has open ("query"); such an instance switches to
     that tab and comes to the front, so a file that is open anywhere is never opened a second time;
  2. the files left over go, in "same window" mode (the default), to the most recently active instance ("open");
     in "new window" mode, or when nothing runs, this process opens them in a window of its own.
A start without files brings the most recent window to the front (same window mode) or opens a new window.
Messages are JSON (never pickle: nothing received is executed). A named mutex serializes the decision, so files
selected together in Explorer (one process each) don't all start their own window. Qt-free: the server hands
each message to a handler (set by main.py, which runs it on the UI thread) and sends back its reply.
"""
from __future__ import annotations

import getpass
import json
import os
import re
import threading

ASFW_ANY = -1
PIPE_DIR = "\\\\.\\pipe\\"
REPLY_TIMEOUT = 10.0      # seconds a running window has to answer (it may be busy for a moment)


def prefix(name: str = "YolongPDFReader") -> str:
    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    return "{}-{}-".format(name, re.sub(r"[^\w.-]", "_", user))


def key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def instances(pre: str) -> list[str]:
    """Pipe addresses of the running instances (other than this process)."""
    own = f"{pre}{os.getpid()}"
    try:
        names = os.listdir(PIPE_DIR)
    except OSError:
        return []
    return [PIPE_DIR + n for n in names if n.startswith(pre) and n != own]


def request(addr: str, msg: dict) -> dict | None:
    """Send one message and wait for the reply; None if that instance is gone or doesn't answer."""
    from multiprocessing.connection import Client
    try:
        conn = Client(addr, family="AF_PIPE")
    except OSError:
        return None
    try:
        conn.send_bytes(json.dumps(msg).encode("utf-8"))
        if not conn.poll(REPLY_TIMEOUT):
            return None
        reply = json.loads(conn.recv_bytes(64 * 1024).decode("utf-8"))
        return reply if isinstance(reply, dict) else None
    except (OSError, EOFError, ValueError):
        return None
    finally:
        conn.close()


class _Lock:
    """Named mutex (per user) held while a start decides where its files go."""

    def __init__(self, name: str):
        self._h = None
        if os.name != "nt":
            return
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
        k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        k32.ReleaseMutex.argtypes = k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        self._k32 = k32
        self._h = k32.CreateMutexW(None, False, "Local\\" + name)
        if self._h:
            k32.WaitForSingleObject(self._h, 15000)     # also returns if a holder died (abandoned)

    def release(self) -> None:
        if self._h:
            self._k32.ReleaseMutex(self._h)
            self._k32.CloseHandle(self._h)
            self._h = None


class Server:
    """Listens for later starts. Messages wait until ready() gives the handler (the window exists by then)."""

    def __init__(self, addr: str):
        from multiprocessing.connection import Listener
        self._listener = Listener(addr, family="AF_PIPE")
        self._handler = None
        self._ready = threading.Event()
        self._closed = False
        threading.Thread(target=self._loop, name="single-instance", daemon=True).start()

    def ready(self, handler) -> None:
        """handler(msg: dict) -> dict, or None if the window didn't answer; called on the listening thread."""
        self._handler = handler
        self._ready.set()

    def _loop(self) -> None:
        while not self._closed:
            try:
                conn = self._listener.accept()
            except OSError:
                if self._closed:
                    return
                continue
            if self._closed:            # the pipe instance accept() was waiting on outlives close()
                conn.close()
                return
            try:
                msg = json.loads(conn.recv_bytes(64 * 1024).decode("utf-8"))
                paths = msg.get("paths") if isinstance(msg, dict) else None
                if (isinstance(paths, list) and all(isinstance(p, str) for p in paths)
                        and msg.get("cmd") in ("query", "open") and self._ready.wait(REPLY_TIMEOUT)):
                    reply = self._handler(msg)
                    # None = the window didn't answer: close without a reply, so the sender's request() returns
                    # None and it opens the files itself (an empty reply would count as "handed over")
                    if reply is not None:
                        conn.send_bytes(json.dumps(reply).encode("utf-8"))
            except (OSError, EOFError, ValueError, AttributeError):
                pass
            finally:
                conn.close()

    def close(self) -> None:
        self._closed = True
        try:
            self._listener.close()
        except OSError:
            pass


def claim(files, new_window: bool, name: str = "YolongPDFReader"):
    """Called at startup, before any window. Returns None when running instances took care of everything (this
    process should exit), otherwise (server, files to open here). server is None if listening failed."""
    files = [os.path.abspath(f) for f in files]
    pre = prefix(name)
    lock = _Lock(pre + "start")
    try:
        if os.name == "nt":      # let a running window come to the front (Windows allows it only if we say so)
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(ASFW_ANY)
        rest, best = list(files), None
        for addr in instances(pre):
            reply = request(addr, {"cmd": "query", "paths": rest})
            if reply is None:
                continue
            found = {key(p) for p in reply.get("open", ()) if isinstance(p, str)}
            rest = [p for p in rest if key(p) not in found]
            active = reply.get("active", 0)
            if best is None or (isinstance(active, (int, float)) and active > best[1]):
                best = (addr, active if isinstance(active, (int, float)) else 0)
        if files and not rest:
            return None                       # every file is already open in some window
        if best is not None and not new_window:
            if request(best[0], {"cmd": "open", "paths": rest}) is not None:
                return None
        try:
            server = Server(f"{PIPE_DIR}{pre}{os.getpid()}")
        except OSError:
            server = None
        return server, rest
    finally:
        lock.release()
