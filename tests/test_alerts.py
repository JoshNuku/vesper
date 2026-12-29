from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import unittest
from unittest import mock

from tests.helpers import DbTestCase, db
import alerts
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
        with mock.patch.object(checker.alerts, "deliver", return_value=True) as send:
            checker.check_releases()
            checker.check_releases()
        self.assertEqual(send.call_count, 1)

    def test_failed_send_is_retried(self):
        with mock.patch.object(checker.alerts, "deliver", side_effect=[False, True]) as send:
            checker.check_releases()
            checker.check_releases()
            checker.check_releases()
        self.assertEqual(send.call_count, 2)


    def test_alert_says_when_and_links_to_the_title(self):
        with mock.patch.object(checker.alerts, "deliver", return_value=True) as deliver:
            checker.check_releases()
        user, title, body = deliver.call_args.args
        self.assertEqual((user, title), ("u", "Show"))
        self.assertIn("tomorrow", body)
        self.assertEqual(deliver.call_args.kwargs["url"], "/?title=tv-7")


class DeliverTest(DbTestCase):
    SUB = ("https://fcm.googleapis.com/fcm/send/abc", "p", "a")

    def setUp(self):
        super().setUp()
        self.add_user("u")
        for name, module, result in (("push", alerts.push, "sent"), ("ntfy", alerts.ntfy, True)):
            patch = mock.patch.object(module, "send", return_value=result)
            setattr(self, name, patch.start())
            self.addCleanup(patch.stop)

    def test_kept_in_the_inbox_even_with_no_device(self):
        self.assertTrue(alerts.deliver("u", "Hi", "there", url="/?title=tv-7"))
        item = db.get_notifications("u")["items"][0]
        self.assertEqual((item["title"], item["body"], item["url"], item["is_read"]), ("Hi", "there", "/?title=tv-7", False))
        self.push.assert_not_called()
        self.ntfy.assert_not_called()

    def test_no_link_is_sent_when_the_address_is_unknown(self):
        db.update_user_settings("u", ntfy_topic="mine")
        with mock.patch.dict("os.environ", {"RENDER_EXTERNAL_URL": ""}):
            alerts.deliver("u", "Hi", "there")
        self.assertIsNone(self.ntfy.call_args.kwargs["click"])

    def test_goes_to_every_device_and_an_existing_topic(self):
        db.save_subscription("u", *self.SUB)
        db.save_subscription("u", "https://web.push.apple.com/x", "p", "a")
        db.update_user_settings("u", ntfy_topic="mine")
        with mock.patch.dict("os.environ", {"RENDER_EXTERNAL_URL": "https://v.test/"}):
            self.assertTrue(alerts.deliver("u", "Hi", "there", url="/?title=tv-7"))
        self.assertEqual(self.push.call_count, 2)
        self.assertEqual(self.ntfy.call_args.args[0], "mine")
        self.assertEqual(self.ntfy.call_args.kwargs["click"], "https://v.test/?title=tv-7")

    def test_a_retry_does_not_repeat_the_inbox_entry(self):
        db.save_subscription("u", *self.SUB)
        self.push.return_value = "failed"
        self.assertFalse(alerts.deliver("u", "Hi", "there", key="k"))
        self.push.return_value = "sent"
        self.assertTrue(alerts.deliver("u", "Hi", "there", key="k"))
        self.assertEqual(len(db.get_notifications("u")["items"]), 1)

    def test_a_device_that_is_gone_is_forgotten(self):
        db.save_subscription("u", *self.SUB)
        self.push.return_value = "gone"
        self.assertTrue(alerts.deliver("u", "Hi", "there"))
        self.assertEqual(db.get_subscriptions("u"), [])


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
