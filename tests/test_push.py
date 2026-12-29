import base64
import contextlib
import http.server
import io
import json
import threading
from unittest import mock

import http_ece
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from tests.helpers import DbTestCase
import push


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class SendTest(DbTestCase):
    """Sends to a local stand-in for a push service and decrypts like a browser."""

    def setUp(self):
        super().setUp()
        self.received = received = []

        class Fake(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                received.append((self.headers, self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(int(self.path[1:]))
                self.end_headers()

            def log_message(self, *args):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.base = f"http://127.0.0.1:{srv.server_port}/"
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.auth = b"0123456789abcdef"

    def send(self, status):
        public = self.key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        with contextlib.redirect_stdout(io.StringIO()):
            return push.send({"endpoint": f"{self.base}{status}", "p256dh": b64(public), "auth": b64(self.auth)}, {"title": "Amélie 🍿"})

    def test_a_browser_can_read_it_and_it_is_signed_with_our_key(self):
        self.assertEqual(self.send(201), "sent")
        headers, body = self.received[0]
        plain = http_ece.decrypt(body, private_key=self.key, auth_secret=self.auth, version="aes128gcm")
        self.assertEqual(json.loads(plain), {"title": "Amélie 🍿"})
        self.assertIn(push.public_key(), headers["Authorization"])

    def test_results(self):
        self.assertEqual([self.send(s) for s in (404, 410, 500, 429)], ["gone", "gone", "failed", "failed"])
        self.base = "http://127.0.0.1:1/"
        self.assertEqual(self.send(201), "failed")
