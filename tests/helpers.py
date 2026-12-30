"""Shared setup: each test gets its own SQLite file and no real network."""
import contextlib
import io
import os
import sys
import tempfile
import unittest

os.environ["DATABASE_URL"] = ""  # set but empty, so a .env file can't point the tests at a real database
os.environ.pop("SEND_TEST", None)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "python"))

import db  # noqa: E402


class DbTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self._old_path = db.DB_PATH
        db.DB_PATH = os.path.join(folder.name, "test.db")
        self.addCleanup(setattr, db, "DB_PATH", self._old_path)
        output = contextlib.redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)
        db.init_db()

    def befriend(self, a, b):
        db.manage_connection(a, b, "request")
        db.manage_connection(b, a, "accept")

    def add_user(self, uid, name=None, public=True):
        db.create_user(uid, uid, "no-password", "")
        # Accounts from before usernames still have a real name and an email
        db._query("UPDATE users SET display_name = ?, email = ? WHERE uid = ?;", (name or uid, f"{uid}@example.test", uid))
        db.update_user_settings(uid, is_public=public)
        return db.get_user(uid)
