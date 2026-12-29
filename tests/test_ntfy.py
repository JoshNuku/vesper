import contextlib
import http.server
import io
import threading
import unittest
from email.header import decode_header, make_header
from unittest import mock

from tests import helpers  # noqa: F401
import ntfy


class SendTest(unittest.TestCase):
    def setUp(self):
        self.received = received = []

        class Fake(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"])).decode("utf-8")
                received.append((self.path, self.headers["Title"], body))
                self.send_response(500 if self.path == "/broken" else 200)
                self.end_headers()

            def log_message(self, *args):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        patch = mock.patch.object(ntfy, "NTFY_URL", f"http://127.0.0.1:{srv.server_port}")
        patch.start()
        self.addCleanup(patch.stop)

    def send(self, topic, title="Hi", body="x"):
        with contextlib.redirect_stdout(io.StringIO()):
            return ntfy.send(topic, title, body)

    def test_emoji_title_is_delivered(self):
        self.assertTrue(self.send("t", "⏰ Time to Watch: Amélie", "🍿 now"))
        path, title, body = self.received[0]
        self.assertEqual((path, str(make_header(decode_header(title))), body),
                         ("/t", "⏰ Time to Watch: Amélie", "🍿 now"))

    def test_line_breaks_cannot_add_headers(self):
        self.assertTrue(self.send("t", "a\r\nPriority: x"))
        self.assertEqual(self.received[0][1], "a Priority: x")

    def test_failure_and_bad_topics_return_false(self):
        self.assertFalse(self.send("broken"))
        for topic in ("", None, "a/b", "a?b", "x" * 65):
            self.assertFalse(self.send(topic))
        self.assertEqual(len(self.received), 1)
