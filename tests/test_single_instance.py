"""Single instance: a later start asks the running windows; open files are shown there, others go to the most
recent window or (new window mode) stay with the new process."""
import os
import threading
import unittest
import itertools
import uuid

from app import single_instance as si

PIDS = itertools.count(100000)     # made-up pids: every fake window gets its own pipe name


class FakeWindow:
    """A running instance: a server on a pipe with a made-up pid and a handler like MainWindow.handover."""

    def __init__(self, name, pid, open_files=(), active=0.0):
        self.open = {si.key(p) for p in open_files}
        self.active = active
        self.hung = False
        self.log = []
        self.server = si.Server(f"{si.PIPE_DIR}{si.prefix(name)}{pid}")
        self.server.ready(self.handle)

    def handle(self, msg):
        self.log.append((msg["cmd"], msg["paths"]))
        if msg["cmd"] == "query":
            return {"open": [p for p in msg["paths"] if si.key(p) in self.open], "active": self.active}
        if self.hung:
            return None                    # like main._Relay.ask when the window doesn't answer in time
        self.open |= {si.key(p) for p in msg["paths"]}
        return {"ok": True}


class SingleInstanceTest(unittest.TestCase):
    def setUp(self):
        self.name = f"YolongPDFTest-{uuid.uuid4().hex[:12]}"
        self.windows = []
        self.a, self.b = os.path.abspath("a.pdf"), os.path.abspath("b.pdf")

    def tearDown(self):
        for w in self.windows:
            w.server.close()

    def window(self, *args, **kw):
        w = FakeWindow(self.name, next(PIDS), *args, **kw)
        self.windows.append(w)
        return w

    def claim(self, files, new_window=False):
        result = si.claim(files, new_window, self.name)
        if result is not None and result[0] is not None:
            self.windows.append(type("W", (), {"server": result[0]})())   # closed in tearDown
        return result

    def test_nothing_running(self):
        server, files = self.claim(["a.pdf"])
        self.assertIsNotNone(server)
        self.assertEqual(files, [self.a])

    def test_same_file_goes_to_its_window(self):
        for new_window in (False, True):
            w = self.window([self.a])
            self.assertIsNone(self.claim([self.a], new_window))
            self.assertEqual(w.log, [("query", [self.a])])
            w.server.close()
            self.windows.remove(w)

    def test_other_file_same_window(self):
        w = self.window([self.a])
        self.assertIsNone(self.claim([self.b]))
        self.assertEqual(w.log, [("query", [self.b]), ("open", [self.b])])

    def test_other_file_new_window(self):
        w = self.window([self.a])
        server, files = self.claim([self.a, self.b], new_window=True)
        self.assertEqual(files, [self.b])                 # a is shown in its window, b opens here
        self.assertEqual(w.log, [("query", [self.a, self.b])])

    def test_most_recent_window_gets_the_file(self):
        old = self.window([self.a], active=10.0)
        new = self.window([], active=20.0)
        self.assertIsNone(self.claim([self.b]))
        self.assertEqual(new.log[-1], ("open", [self.b]))
        self.assertEqual([c for c, _ in old.log], ["query"])

    def test_start_without_files(self):
        w = self.window([self.a])
        self.assertIsNone(self.claim([]))                 # same window: bring the window forward
        self.assertEqual(w.log[-1], ("open", []))
        server, files = self.claim([], new_window=True)   # new window mode: a window of its own
        self.assertEqual(files, [])

    def test_hung_window_does_not_swallow_files(self):
        w = self.window([self.a])
        w.hung = True
        server, files = self.claim([self.b])              # not handed over: this process opens it
        self.assertEqual(files, [self.b])
        self.assertIsNotNone(server)
        self.assertEqual(w.log, [("query", [self.b]), ("open", [self.b])])

    def test_relay_timeout(self):
        import main
        relay = main._Relay()                             # nothing runs the queued signal here
        old, si.REPLY_TIMEOUT = si.REPLY_TIMEOUT, 0.05
        try:
            self.assertIsNone(relay.ask({"cmd": "open", "paths": []}))
        finally:
            si.REPLY_TIMEOUT = old

    def test_expired_message_is_not_handled(self):
        """The sender gave up and opens the files itself: the window must not open them as well later."""
        import main
        relay, handled = main._Relay(), []
        relay.handler = handled.append
        for expired, n in ((True, 0), (False, 1)):
            relay.answer({"msg": {}, "reply": None, "done": threading.Event(), "expired": expired})
            self.assertEqual(len(handled), n)

    def test_bad_message_is_ignored(self):
        from multiprocessing.connection import Client
        w = self.window([self.a])
        addr = si.instances(si.prefix(self.name))[0]
        c = Client(addr, family="AF_PIPE")
        c.send_bytes(b"not json")
        c.close()
        self.assertIsNone(self.claim([self.a]))           # still answering
        self.assertEqual(w.log, [("query", [self.a])])


if __name__ == "__main__":
    unittest.main()
