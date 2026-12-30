"""Keeps a few database connections open, because opening one is slow."""
import threading
import time


class _Lent:
    """Works like the connection itself, but close() gives it back."""

    def __init__(self, conn, give_back):
        self._conn, self._give_back = conn, give_back

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def close(self):
        conn, self._conn = self._conn, None
        if conn is not None:
            self._give_back(conn)


class Pool:
    """keep: how many to hold when idle. trust: seconds before an idle one is checked."""

    def __init__(self, connect, keep=5, trust=30, clock=time.monotonic):
        self._connect, self._keep, self._trust, self._clock = connect, keep, trust, clock
        self._idle = []
        self._lock = threading.Lock()

    def get(self, url):
        while True:
            with self._lock:
                if not self._idle:
                    break
                conn, its_url, since = self._idle.pop()
            if its_url == url and (self._clock() - since <= self._trust or self._works(conn)):
                return self._lend(conn, url)
            self._discard(conn)
        return self._lend(self._connect(url), url)

    def _lend(self, conn, url):
        return _Lent(conn, lambda c: self._give_back(c, url))

    def _give_back(self, conn, url):
        try:
            conn.rollback()  # whatever wasn't saved must not reach the next person
        except Exception:
            return self._discard(conn)
        with self._lock:
            if len(self._idle) < self._keep:
                self._idle.append((conn, url, self._clock()))
                return
        self._discard(conn)

    @staticmethod
    def _works(conn):
        try:
            conn.cursor().execute("SELECT 1")
            return True
        except Exception:
            return False

    @staticmethod
    def _discard(conn):
        try:
            conn.close()
        except Exception:
            pass
