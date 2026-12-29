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


def in_days(days):
    return str(date.today() + timedelta(days=days))


class ReleaseCheckTest(DbTestCase):
    def setUp(self):
        super().setUp()
        self.add_user("u")
        db.add_to_watchlist({"tmdb_id": 7, "type": "tv", "title": "Show"}, user_id="u")
        self.reply = mock.Mock()
        self.airs(0, number=2)
        get = mock.patch.object(checker.requests, "get", return_value=self.reply)
        get.start()
        self.addCleanup(get.stop)

    def airs(self, days, number):
        self.reply.json.return_value = {"next_episode_to_air": {
            "air_date": in_days(days), "season_number": 1, "episode_number": number, "name": "Two"}}

    def film_opens(self, **countries):
        """country code -> list of (TMDB release type, days from now)"""
        db.remove_from_watchlist(7, "u")
        db.add_to_watchlist({"tmdb_id": 8, "type": "movie", "title": "Film"}, user_id="u")
        self.reply.json.return_value = {"results": [
            {"iso_3166_1": code, "release_dates": [{"type": t, "release_date": in_days(d) + "T00:00:00.000Z"} for t, d in dates]}
            for code, dates in countries.items()]}

    def alerts_sent(self):
        with mock.patch.object(checker.alerts, "deliver", return_value=True) as deliver:
            checker.check_releases()
        return [c.args[2] for c in deliver.call_args_list]

    def test_episodes_alert_only_on_the_day(self):
        for days in (7, 3, 1):
            self.airs(days, number=2)
            self.assertEqual(self.alerts_sent(), [], days)
        self.airs(0, number=2)
        self.assertEqual(self.alerts_sent(), ["Out today: Season 1 Ep 2 ('Two')"])

    def test_a_new_season_alerts_a_week_before_and_on_the_day(self):
        for days, count in ((7, 1), (3, 0), (1, 0), (0, 1)):
            self.airs(days, number=1)
            self.assertEqual(len(self.alerts_sent()), count, days)

    def test_films_alert_a_week_before_and_on_the_day(self):
        for days, expected in ((7, ["One week to go: Cinema Release"]), (3, []), (1, []), (0, ["Out today: Cinema Release"])):
            self.film_opens(US=[(3, days)])
            db.update_user_settings("u", country="US")
            self.assertEqual(self.alerts_sent(), expected, days)

    def test_films_use_the_persons_own_country(self):
        db.update_user_settings("u", country="GB")
        self.film_opens(US=[(3, 0)], GB=[(3, 7)])
        self.assertEqual(self.alerts_sent(), ["One week to go: Cinema Release"])

    def test_films_fall_back_to_marked_us_dates(self):
        db.update_user_settings("u", country="GH")
        self.film_opens(US=[(4, 0)], GB=[(3, 7)])
        self.assertEqual(self.alerts_sent(), ["Out today: Digital Release (US)"])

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
        self.assertIn("today", body)
        self.assertEqual(deliver.call_args.kwargs["url"], "/?title=tv-7")


class DeliverTest(DbTestCase):
    SUB = ("https://fcm.googleapis.com/fcm/send/abc", "p", "a")

    def setUp(self):
        super().setUp()
        self.add_user("u")
        patch = mock.patch.object(alerts.push, "send", return_value="sent")
        self.push = patch.start()
        self.addCleanup(patch.stop)

    def test_kept_in_the_inbox_even_with_no_device(self):
        self.assertTrue(alerts.deliver("u", "Hi", "there", url="/?title=tv-7"))
        item = db.get_notifications("u")["items"][0]
        self.assertEqual((item["title"], item["body"], item["url"], item["is_read"]), ("Hi", "there", "/?title=tv-7", False))
        self.push.assert_not_called()

    def test_goes_to_every_device(self):
        db.save_subscription("u", *self.SUB)
        db.save_subscription("u", "https://web.push.apple.com/x", "p", "a")
        self.assertTrue(alerts.deliver("u", "Hi", "there", url="/?title=tv-7"))
        self.assertEqual(self.push.call_count, 2)
        self.assertEqual(self.push.call_args.args[1], {"title": "Hi", "body": "there", "url": "/?title=tv-7"})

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
