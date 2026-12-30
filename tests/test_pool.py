"""Database connections are kept open and shared, never two people at once."""
import unittest
from unittest import mock

from tests import helpers  # noqa: F401  (finds the python folder)
import pool


class FakeConnection:
    def __init__(self):
        self.closed = False
        self.broken = False
        self.log = []

    def rollback(self):
        if self.broken:
            raise OSError("gone")
        self.log.append("rollback")

    def cursor(self):
        connection = self

        class Cursor:
            def execute(self, sql):
                if connection.broken:
                    raise OSError("gone")
                connection.log.append(sql)
        return Cursor()

    def close(self):
        self.closed = True


class PoolTest(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.opened = []
        self.pool = pool.Pool(self.open, keep=2, trust=30, clock=lambda: self.now)

    def open(self, url):
        self.opened.append(FakeConnection())
        return self.opened[-1]

    def test_a_finished_connection_is_used_again(self):
        self.pool.get("a").close()
        self.pool.get("a").close()
        self.assertEqual(len(self.opened), 1)
        self.assertEqual(self.opened[0].log, ["rollback", "rollback"])  # nothing half-done is passed on

    def test_two_at_once_get_different_connections(self):
        first, second = self.pool.get("a"), self.pool.get("a")
        self.assertEqual(len(self.opened), 2)
        first.close()
        first.close()  # closing twice must not hand it to two people
        self.pool.get("a")
        self.pool.get("a")
        self.assertEqual(len(self.opened), 3)
        second.close()

    def test_only_a_few_are_kept(self):
        for c in [self.pool.get("a") for _ in range(4)]:
            c.close()
        self.assertEqual(sum(c.closed for c in self.opened), 2)

    def test_one_that_broke_in_use_is_thrown_away(self):
        c = self.pool.get("a")
        self.opened[0].broken = True
        c.close()
        self.pool.get("a")
        self.assertEqual((len(self.opened), self.opened[0].closed), (2, True))

    def test_one_that_sat_idle_is_checked_first(self):
        self.pool.get("a").close()
        self.now = 31
        self.pool.get("a").close()
        self.assertEqual(len(self.opened), 1)
        self.assertIn("SELECT 1", self.opened[0].log)
        self.opened[0].broken = True
        self.now = 62
        self.pool.get("a")
        self.assertEqual((len(self.opened), self.opened[0].closed), (2, True))

    def test_another_databases_connection_is_never_used(self):
        self.pool.get("a").close()
        self.pool.get("b")
        self.assertEqual((len(self.opened), self.opened[0].closed), (2, True))


if __name__ == "__main__":
    unittest.main()
