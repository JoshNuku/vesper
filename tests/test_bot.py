"""The Vesper bot: one true post a day, labelled, and easy to mute."""
from datetime import datetime, timedelta, timezone
from unittest import mock

from tests.helpers import DbTestCase
from tests.test_server import ServerTestCase

import bot  # noqa: E402
import db  # noqa: E402

MONDAY = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)


def film(number, **more):
    return {"id": number, "title": f"Film {number}", "poster_path": f"/{number}.jpg", "vote_count": 12345, "vote_average": 8.44, **more}


class DailyPostTest(DbTestCase):
    def setUp(self):
        super().setUp()
        self.asked = []
        self.answers = {}
        db.create_user("ann", "ann", "x", "")

    def get(self, path, **params):
        self.asked.append((path, params))
        answer = self.answers.get(path, [])
        if isinstance(answer, Exception):
            raise answer
        return {"results": answer(params) if callable(answer) else answer}

    def posts(self):
        return db.get_events("ann", also=bot.UID)

    def test_one_post_a_day_and_never_the_same_title_twice(self):
        self.answers["trending/movie/week"] = [film(1), film(2)]
        self.assertTrue(bot.post_daily(self.get, MONDAY))
        self.assertFalse(bot.post_daily(self.get, MONDAY + timedelta(hours=3)))
        self.assertTrue(bot.post_daily(self.get, MONDAY + timedelta(days=7)))
        self.assertEqual(sorted(p["tmdb_id"] for p in self.posts()), [1, 2])
        self.assertEqual({(p["uid"], p["type"]) for p in self.posts()}, {(bot.UID, "movie")})

    def test_it_waits_for_the_morning_except_for_its_first_post(self):
        self.answers["trending/movie/week"] = [film(1), film(2)]
        night = MONDAY.replace(hour=1)
        self.assertTrue(bot.post_daily(self.get, night))
        self.assertFalse(bot.post_daily(self.get, night + timedelta(days=7)))

    def test_a_failed_lookup_is_tried_again_later(self):
        self.answers["trending/movie/week"] = OSError()
        self.assertFalse(bot.post_daily(self.get, MONDAY))
        self.answers["trending/movie/week"] = [film(1)]
        self.assertTrue(bot.post_daily(self.get, MONDAY))

    def test_a_day_with_no_news_falls_back_to_something_true(self):
        self.answers["movie/top_rated"] = [film(9)]
        friday = MONDAY + timedelta(days=4)
        self.assertTrue(bot.post_daily(self.get, friday))
        self.assertIn("8.4", self.posts()[0]["text"])

    def test_every_day_says_only_what_the_data_says(self):
        self.answers.update({"trending/movie/week": [film(1)], "trending/tv/week": [film(2)], "movie/top_rated": [film(3)],
                             "discover/movie": lambda p: [film(100 + len(self.asked), release_date=p.get("release_date.lte") or p["primary_release_date.gte"])]})
        texts = []
        for day in range(7):
            when = MONDAY + timedelta(days=day)
            self.assertTrue(bot.post_daily(self.get, when), when)
            texts.append(max(self.posts(), key=lambda p: p["id"])["text"])
        self.assertEqual(len(set(texts)), 7)
        self.assertIn("in the US", texts[1])
        self.assertIn("30 January", texts[3])
        self.assertIn("US cinemas on 1 January", texts[4])
        self.assertIn("50 years ago, on 3 January 1977", texts[6])

    def test_it_does_not_ask_who_has_seen_what_is_not_out(self):
        self.answers["trending/movie/week"] = [film(1, release_date="2027-02-01")]
        self.answers["trending/tv/week"] = [film(2, first_air_date="2027-02-01")]
        for day in (0, 2):
            bot.post_daily(self.get, MONDAY + timedelta(days=day))
        self.assertEqual({p["text"] for p in self.posts()}, {"Trending this week, and not out yet. Save it to get an alert."})
        self.assertEqual({p["type"] for p in self.posts()}, {"movie", "tv"})

    def test_a_rating_from_a_handful_of_people_is_not_news(self):
        self.answers["movie/top_rated"] = [film(1, vote_count=390), film(2)]
        bot.post_daily(self.get, MONDAY)
        self.assertEqual([p["tmdb_id"] for p in self.posts()], [2])

    def test_titles_without_a_poster_or_for_adults_are_skipped(self):
        self.answers["trending/movie/week"] = [film(1, poster_path=None), film(2, adult=True), film(3)]
        bot.post_daily(self.get, MONDAY)
        self.assertEqual([p["tmdb_id"] for p in self.posts()], [3])


class BotAccountTest(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.add_user("ann")
        self.add_user("bob")

    def bot_says(self, number, days_ago=0):
        db.ensure_bot(bot.UID, bot.NAME, bot.PHOTO)
        db.add_comment(bot.UID, number, f"News {number}", media_type="movie")
        at = (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")
        db._query("UPDATE comments SET created_at = ? WHERE user_id = ? AND tmdb_id = ?;", (at, bot.UID, number))

    def feed(self, user="ann"):
        return self.call("GET", "/api/feed", user=user)[1]

    def test_everyone_sees_it_labelled(self):
        self.bot_says(1)
        self.assertEqual([(p["text"], p["user"]["bot"]) for p in self.feed()], [("News 1", True)])
        self.call("POST", "/api/comments", {"tmdb_id": 5, "content": "mine", "media_type": "movie"}, "ann")
        self.assertEqual({p["text"]: p["user"]["bot"] for p in self.feed()}, {"News 1": True, "mine": False})

    def test_old_news_is_left_out(self):
        self.bot_says(1, days_ago=9)
        self.bot_says(2, days_ago=2)
        self.assertEqual([p["text"] for p in self.feed()], ["News 2"])

    def test_it_goes_quiet_when_friends_are_posting(self):
        self.bot_says(1, days_ago=2)
        self.bot_says(2, days_ago=1)
        self.call("POST", "/api/connections", {"receiver_id": "bob"}, "ann")
        for number in range(10, 15):
            self.call("POST", "/api/comments", {"tmdb_id": number, "content": "hi", "media_type": "movie"}, "bob")
        self.assertEqual([p["text"] for p in self.feed() if p["user"]["bot"]], ["News 2"])

    def test_muting(self):
        self.bot_says(1)
        user = self.call("POST", "/api/user/settings", {"mute_bot": True}, "ann")[1]
        self.assertIs(user["mute_bot"], True)
        self.assertEqual(self.feed(), [])
        self.assertEqual(len(self.feed("bob")), 1)
        self.assertIs(self.call("POST", "/api/user/settings", {"country": "GH"}, "ann")[1]["mute_bot"], True)
        self.assertIs(self.call("POST", "/api/user/settings", {"mute_bot": False}, "ann")[1]["mute_bot"], False)

    def test_nobody_can_be_it_find_it_or_befriend_it(self):
        self.bot_says(1)
        self.assertEqual(self.call("POST", "/api/signup", {"username": "VESPER", "password": "long enough", "avatar": "cat"})[0], 409)
        for password in ("!", "long enough", ""):
            self.assertEqual(self.call("POST", "/api/login", {"username": "vesper", "password": password})[0], 403)
        self.assertEqual(self.call("GET", "/api/users/search?query=vesper", user="ann")[1], [])
        self.assertEqual(self.call("POST", "/api/connections", {"receiver_id": bot.UID}, "ann")[0], 403)

    def test_the_name_is_taken_before_its_first_post(self):
        self.assertEqual(self.call("POST", "/api/signup", {"username": "Vesper", "password": "long enough", "avatar": "cat"})[0], 409)

    def test_likes_and_replies_work_without_alerting_a_bot(self):
        self.bot_says(1)
        post = self.feed()[0]
        with mock.patch("server.get_media_brief", return_value={"title": "Film", "poster_path": None, "type": "movie"}):
            self.assertEqual(self.call("POST", "/api/like", {"kind": "commented", "id": post["id"], "on": True}, "ann")[0], 200)
            self.assertEqual(self.call("POST", "/api/comments", {"tmdb_id": 1, "content": "nice", "parent_id": post["id"]}, "ann")[0], 200)
        self.assertEqual([(p["likes"], p["replies"]) for p in self.feed()], [(1, 1)])
        self.assertEqual(db.get_notifications(bot.UID)["items"], [])
