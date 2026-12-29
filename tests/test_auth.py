import unittest
from unittest import mock

from tests import helpers  # noqa: F401
import auth

GOOD = {"sub": "u1", "email": "a@b.c", "name": "Ann", "picture": "https://x/y.png",
        "iss": "https://securetoken.google.com/swivel-ec2db"}


class VerifyTokenTest(unittest.TestCase):
    def verify(self, header, **kw):
        with mock.patch.object(auth.id_token, "verify_firebase_token", **kw) as fake:
            return auth.verify_token(header), fake

    def test_rejects_missing_or_malformed_header(self):
        for header in (None, "", "Basic abc", "Bearer ", "abc"):
            with self.subTest(header=header), self.assertRaises(auth.AuthError):
                self.verify(header, return_value=GOOD)

    def test_rejects_token_the_verifier_refuses(self):
        with self.assertRaises(auth.AuthError):
            self.verify("Bearer forged", side_effect=ValueError("bad signature"))

    def test_rejects_other_issuer(self):
        with self.assertRaises(auth.AuthError):
            self.verify("Bearer t", return_value={**GOOD, "iss": "https://evil.test"})

    def test_rejects_token_without_a_subject(self):
        with self.assertRaises(auth.AuthError):
            self.verify("Bearer t", return_value={**GOOD, "sub": ""})

    def test_returns_identity_for_this_project(self):
        user, fake = self.verify("Bearer good", return_value=GOOD)
        self.assertEqual(user, {"uid": "u1", "email": "a@b.c", "name": "Ann", "picture": "https://x/y.png"})
        self.assertEqual(fake.call_args.args[0], "good")
        self.assertEqual(fake.call_args.kwargs["audience"], "swivel-ec2db")

    def test_really_rejects_an_unsigned_token(self):
        with mock.patch.object(auth, "_request", return_value=mock.Mock(status=200, data=b"{}")):
            with self.assertRaises(auth.AuthError):
                auth.verify_token("Bearer eyJhbGciOiJub25lIn0.eyJzdWIiOiJ1MSJ9.")

    def test_tolerates_a_little_clock_drift(self):
        _, fake = self.verify("Bearer good", return_value=GOOD)
        self.assertEqual(fake.call_args.kwargs["clock_skew_in_seconds"], 10)


class CachedCertsTest(unittest.TestCase):
    def test_signing_keys_are_reused_then_refreshed(self):
        now = [1000.0]
        fetch = mock.Mock(return_value=mock.Mock(status=200))
        certs = auth.CachedCerts(fetch, clock=lambda: now[0])
        certs("https://certs", method="GET")
        certs("https://certs", method="GET")
        self.assertEqual(fetch.call_count, 1)
        now[0] += 3601
        certs("https://certs", method="GET")
        self.assertEqual(fetch.call_count, 2)

    def test_failed_downloads_are_not_kept(self):
        fetch = mock.Mock(side_effect=[mock.Mock(status=500), mock.Mock(status=200)])
        certs = auth.CachedCerts(fetch, clock=lambda: 0)
        self.assertEqual(certs("u").status, 500)
        self.assertEqual(certs("u").status, 200)
