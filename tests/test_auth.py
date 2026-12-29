import unittest
from unittest import mock

from tests.helpers import DbTestCase, db
import auth


class UsernameTest(unittest.TestCase):
    def test_allows_short_plain_names_only(self):
        for good in ("ama", "Kofi_99", "a" * 20):
            self.assertTrue(auth.valid_username(good), good)
        for bad in ("ab", "a" * 21, "two words", "é" * 4, "<b>x</b>", "ama\n", "", None, 5, ["ama"]):
            self.assertFalse(auth.valid_username(bad), bad)

    def test_passwords_need_eight_characters(self):
        self.assertTrue(auth.valid_password("8 chars!"))
        for bad in ("short", "x" * 129, None, 12345678):
            self.assertFalse(auth.valid_password(bad), bad)


class PasswordTest(unittest.TestCase):
    def test_only_the_right_password_matches_and_it_is_not_stored(self):
        saved = auth.hash_password("correct horse")
        self.assertNotIn("correct", saved)
        self.assertNotEqual(saved, auth.hash_password("correct horse"))
        self.assertTrue(auth.password_matches("correct horse", saved))
        self.assertFalse(auth.password_matches("wrong horse", saved))

    def test_accounts_without_a_password_never_match(self):
        for saved in (None, "", "junk"):
            self.assertFalse(auth.password_matches("", saved))


class SessionTest(DbTestCase):
    def test_a_token_names_its_owner_until_signed_out(self):
        self.add_user("u1")
        token = auth.start_session("u1")
        self.assertEqual(auth.verify_token(f"Bearer {token}"), {"uid": "u1"})
        self.assertNotIn(token, str(db._query("SELECT * FROM sessions;", fetch=True)))
        auth.end_session(f"Bearer {token}")
        with self.assertRaises(auth.AuthError):
            auth.verify_token(f"Bearer {token}")

    def test_rejects_missing_malformed_and_made_up_tokens(self):
        for header in (None, "", "Basic abc", "Bearer ", "abc", "Bearer made-up"):
            with self.subTest(header=header), self.assertRaises(auth.AuthError):
                auth.verify_token(header)

    def test_sessions_run_out_unless_used(self):
        self.add_user("u1")
        now = [1_000_000]
        with mock.patch.object(auth.time, "time", side_effect=lambda: now[0]):
            header = f"Bearer {auth.start_session('u1')}"
            now[0] += auth.SESSION_SECONDS - 10
            auth.extend_session(header)
            now[0] += auth.SESSION_SECONDS - 10
            self.assertEqual(auth.verify_token(header)["uid"], "u1")
            now[0] += 20
            with self.assertRaises(auth.AuthError):
                auth.verify_token(header)


class GuessLimitTest(unittest.TestCase):
    def test_too_many_wrong_guesses_are_refused_for_a_while(self):
        now = [0.0]
        limit = auth.GuessLimit(tries=3, seconds=60, clock=lambda: now[0])
        self.assertEqual([limit.allow("ama") for _ in range(4)], [True, True, True, False])
        self.assertTrue(limit.allow("kofi"))
        now[0] = 61
        self.assertTrue(limit.allow("ama"))

    def test_signing_in_clears_the_count(self):
        limit = auth.GuessLimit(tries=2, seconds=60)
        limit.allow("ama")
        limit.clear("ama")
        self.assertEqual([limit.allow("ama"), limit.allow("ama")], [True, True])
