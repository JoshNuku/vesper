from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import unittest
from unittest import mock

from tests.helpers import DbTestCase, db
import checker


class LedgerTest(DbTestCase):
    def test_claim_once_until_released(self):
        self.assertTrue(db.claim_alert("u", "k"))
        self.assertFalse(db.claim_alert("u", "k"))
        self.assertTrue(db.claim_alert("other", "k"))
        db.release_alert("u", "k")
        self.assertTrue(db.claim_alert("u", "k"))

    def test_only_one_of_many_simultaneous_claims_wins(self):
        with ThreadPoolExecutor(10) as pool:
            wins = list(pool.map(lambda _: db.claim_alert("u", "k"), range(10)))
        self.assertEqual(wins.count(True), 1)


class ReleaseCheckTest(DbTestCase):
    def setUp(self):
        super().setUp()
        self.add_user("u")
        db.add_to_watchlist({"tmdb_id": 7, "type": "tv", "title": "Show"}, user_id="u")
        tomorrow = str(date.today() + timedelta(days=1))
        reply = mock.Mock()
        reply.json.return_value = {"next_episode_to_air": {
            "air_date": tomorrow, "season_number": 1, "episode_number": 2, "name": "Two"}}
        get = mock.patch.object(checker.requests, "get", return_value=reply)
        get.start()
        self.addCleanup(get.stop)

    def test_repeated_checks_send_once(self):
        with mock.patch.object(checker, "send_push_notification", return_value=True) as send:
            checker.check_releases()
            checker.check_releases()
        self.assertEqual(send.call_count, 1)

    def test_failed_send_is_retried(self):
        with mock.patch.object(checker, "send_push_notification", side_effect=[False, True]) as send:
            checker.check_releases()
            checker.check_releases()
            checker.check_releases()
        self.assertEqual(send.call_count, 2)


class ReminderTimeTest(DbTestCase):
    def add(self, when, user="u"):
        return db.add_custom_reminder(user, 7, "Show", "tv", "", when, "")

    def test_to_utc(self):
        self.assertEqual(db.to_utc("2026-01-01T20:00:00+02:00"), "2026-01-01 18:00:00")
        self.assertEqual(db.to_utc("2026-01-01T20:00:00.000Z"), "2026-01-01 20:00:00")
        self.assertEqual(db.to_utc("2026-01-01T20:00"), "2026-01-01 20:00:00")
        with self.assertRaises(ValueError):
            db.to_utc("soon")

    def test_due_uses_utc(self):
        now = datetime.now(timezone.utc)
        ahead = timezone(timedelta(hours=9))
        self.add((now - timedelta(minutes=5)).astimezone(ahead).isoformat())
        self.add((now + timedelta(minutes=5)).astimezone(ahead).isoformat())
        self.assertEqual([r["id"] for r in db.get_due_reminders()], [1])

    @unittest.skipIf(db.get_db_url(), "SQLite stores these as text")
    def test_older_rows_without_seconds_are_still_due(self):
        conn = db.get_connection()
        conn.execute("INSERT INTO custom_reminders (user_id, tmdb_id, media_title, remind_at) VALUES ('u', 1, 'Old', ?)",
                     ((datetime.now(timezone.utc) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M"),))
        conn.commit()
        conn.close()
        self.assertEqual(len(db.get_due_reminders()), 1)
        self.assertRegex(db.get_user_reminders("u")[0]["remind_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:00Z$")

    def test_times_returned_are_marked_utc(self):
        self.assertEqual(self.add("2030-01-01T20:00:00+02:00")["remind_at"], "2030-01-01T18:00:00Z")
        self.assertEqual(db.get_user_reminders("u")[0]["remind_at"], "2030-01-01T18:00:00Z")

    def test_only_the_owner_can_update(self):
        rid = self.add("2030-01-01T20:00:00Z")["id"]
        self.assertFalse(db.update_custom_reminder(rid, "other", "2031-01-01T00:00:00Z", "x"))
        self.assertTrue(db.update_custom_reminder(rid, "u", "2032-01-01T00:00:00Z", "mine"))
        row = db.get_user_reminders("u")[0]
        self.assertEqual((row["remind_at"], row["note"]), ("2032-01-01T00:00:00Z", "mine"))
