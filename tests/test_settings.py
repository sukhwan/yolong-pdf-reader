"""Settings migration from earlier names ("YolongPDF", "Yolong PDF") to "Yolong PDF Reader". INI files stand in for
the registry."""
import os
import tempfile
import unittest

from PySide6.QtCore import QSettings

from app.settings import MAX_POSITIONS, Settings, migrate, remove_old_key


class MigrateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        ini = lambda name: QSettings(os.path.join(self.tmp.name, name), QSettings.Format.IniFormat)
        self.old, self.new = ini("old.ini"), ini("new.ini")

    def test_moves_old_values_once_and_new_values_win(self):
        self.old.setValue("recent_files", ["a.pdf", "b.pdf"])
        self.old.setValue("language", "en")
        self.new.setValue("language", "ko")          # written by the installer
        migrate(self.new, self.old)
        self.assertEqual(self.new.value("recent_files"), ["a.pdf", "b.pdf"])
        self.assertEqual(self.new.value("language"), "ko")
        self.assertEqual(self.old.allKeys(), [])
        self.new.setValue("recent_files", ["c.pdf"])
        migrate(self.new, self.old)                  # nothing left to move
        self.assertEqual(self.new.value("recent_files"), ["c.pdf"])

    def test_remove_old_key_only_when_empty(self):
        sw = QSettings(os.path.join(self.tmp.name, "software.ini"), QSettings.Format.IniFormat)
        sw.setValue("YolongPDF/Capabilities/ApplicationName", "YolongPDF")    # 1.0.0 still installed
        sw.setValue("Other/x", 1)
        remove_old_key(sw, "YolongPDF")
        self.assertIn("YolongPDF", sw.childGroups())
        sw.remove("YolongPDF/Capabilities/ApplicationName")
        remove_old_key(sw, "YolongPDF")
        self.assertEqual(sw.childGroups(), ["Other"])
        remove_old_key(sw, "YolongPDF")              # nothing to do

    def test_two_old_names_newest_wins(self):
        older = QSettings(os.path.join(self.tmp.name, "older.ini"), QSettings.Format.IniFormat)
        older.setValue("language", "en")             # first 1.0.0 ("YolongPDF")
        older.setValue("last_dir", "C:/old")
        self.old.setValue("language", "ko")          # re-released 1.0.0 ("Yolong PDF")
        for old in (self.old, older):                # newest first, as Settings() does
            migrate(self.new, old)
        self.assertEqual(self.new.value("language"), "ko")
        self.assertEqual(self.new.value("last_dir"), "C:/old")

    def test_no_old_settings(self):
        migrate(self.new, self.old)
        self.assertEqual(self.new.allKeys(), [])


class PositionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = Settings(os.path.join(self.tmp.name, "s.ini"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_store_and_replace(self):
        path = os.path.join(self.tmp.name, "가나.pdf")
        self.assertIsNone(self.s.position(path))
        self.s.set_position(path, 7, 1.5)
        self.assertEqual(self.s.position(path.upper()), (7, 1.5))   # case-insensitive on Windows
        self.s.set_position(path, 3)
        self.assertEqual(self.s.position(path), (3, 0.0))
        self.assertEqual(len(self.s._positions()), 1)

    def test_limit_and_bad_value(self):
        for i in range(MAX_POSITIONS + 5):
            self.s.set_position(os.path.join(self.tmp.name, f"{i}.pdf"), i)
        self.assertEqual(len(self.s._positions()), MAX_POSITIONS)
        self.assertIsNone(self.s.position(os.path.join(self.tmp.name, "0.pdf")))   # oldest dropped
        self.s._s.setValue("positions", "not json")
        self.assertIsNone(self.s.position(os.path.join(self.tmp.name, "1.pdf")))


if __name__ == "__main__":
    unittest.main()
