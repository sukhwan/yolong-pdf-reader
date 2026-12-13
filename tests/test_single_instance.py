"""Single instance: a later start hands its files to the running one over a named pipe."""
import os
import threading
import time
import unittest
import uuid

from app import single_instance


class SingleInstanceTest(unittest.TestCase):
    def setUp(self):
        self.addr = single_instance.address(f"YolongPDFTest-{uuid.uuid4().hex}")

    def test_no_instance_running(self):
        self.assertFalse(single_instance.send(["a.pdf"], self.addr))

    def test_second_start_hands_over_files(self):
        got, done = [], threading.Event()
        server = single_instance.claim([], lambda p: (got.append(p), done.set()), self.addr)
        self.assertTrue(server)
        try:
            self.assertIsNone(single_instance.claim(["x.pdf", "D:/b.pdf"], None, self.addr))   # -> exit
            self.assertTrue(done.wait(5))
            self.assertEqual(got, [[os.path.abspath("x.pdf"), os.path.abspath("D:/b.pdf")]])
            done.clear()
            self.assertTrue(single_instance.send([], self.addr))          # started without files
            self.assertTrue(done.wait(5))
            self.assertEqual(got[-1], [])
        finally:
            server.close()

    def test_only_one_server(self):
        server = single_instance.Server(lambda p: None, self.addr)
        try:
            with self.assertRaises(OSError):
                single_instance.Server(lambda p: None, self.addr)
        finally:
            server.close()

    def test_bad_message_is_ignored(self):
        from multiprocessing.connection import Client
        got, done = [], threading.Event()
        server = single_instance.Server(lambda p: (got.append(p), done.set()), self.addr)
        try:
            c = Client(self.addr, family="AF_PIPE")
            c.send_bytes(b"not json")
            c.close()
            self.assertTrue(single_instance.send(["ok.pdf"], self.addr))   # still listening
            self.assertTrue(done.wait(5))
            self.assertEqual(got, [[os.path.abspath("ok.pdf")]])
        finally:
            server.close()


if __name__ == "__main__":
    unittest.main()
