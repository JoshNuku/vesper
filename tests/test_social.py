"""Friend requests, blocking, reporting, invites, leaving, and watching things."""
import os
import unittest
from unittest import mock

from tests.helpers import db
from tests.test_server import ServerTestCase
import auth
import checker
import server
import titles
import watching

FILM = {"tmdb_id": 603, "type": "movie", "title": "The Matrix", "poster_path": "/m.jpg", "release_year": "1999"}


class SocialTestCase(ServerTestCase):
    def post(self, path, body, user):
        return self.call("POST", path, body, user)

    def get(self, path, user):
        return self.call("GET", path, user=user)[1]

    def inbox(self, user):
        return [(n["title"], n["body"]) for n in self.get("/api/notifications", user)["items"]]


class RequestTest(SocialTestCase):
    def ask(self, me, other, action="request"):
        return self.post("/api/connections", {"receiver_id": other, "action": action}, me)

    def test_nobody_is_a_friend_until_they_say_yes(self):
        self.assertEqual(self.ask("ann", "bob"), (200, {"status": "success", "state": "sent"}))
        self.assertFalse(db.are_connected("ann", "bob"))
        self.assertEqual(self.get("/api/connections", "ann"), [])
        self.assertEqual([p["uid"] for p in self.get("/api/requests", "bob")["incoming"]], ["ann"])
        self.assertEqual(self.get("/api/requests", "ann"), {"incoming": [], "sent": ["bob"]})
        self.assertEqual(self.get("/api/profile?uid=ann", "bob")["state"], "received")
        self.assertEqual(self.inbox("bob"), [("ann", "Wants to be your friend")])
        self.assertEqual(self.ask("bob", "ann", "accept")[1]["state"], "friends")
        self.assertTrue(db.are_connected("ann", "bob"))
        self.assertEqual(self.inbox("ann"), [("bob", "Accepted your friend request")])

    def test_you_cannot_accept_your_own_request(self):
        self.ask("ann", "bob")
        self.assertEqual(self.ask("ann", "bob", "accept")[0], 404)
        self.assertFalse(db.are_connected("ann", "bob"))

    def test_asking_someone_who_asked_you_makes_you_friends(self):
        self.ask("ann", "bob")
        self.assertEqual(self.ask("bob", "ann")[1]["state"], "friends")
        self.assertEqual(len(self.get("/api/connections", "ann")), 1)

    def test_saying_no_is_quiet_and_asking_again_does_not_pester(self):
        self.ask("ann", "bob")
        self.ask("bob", "ann", "remove")
        self.ask("ann", "bob")
        self.assertEqual((self.inbox("ann"), len(self.inbox("bob"))), ([], 1))

    def test_a_request_does_not_open_a_private_page(self):
        db.manage_connection("cat", "ann", "request")
        db.update_user_settings("cat", is_public=False)
        self.assertTrue(self.get("/api/profile?uid=cat", "ann")["private"])


class BlockTest(SocialTestCase):
    def setUp(self):
        super().setUp()
        self.befriend("ann", "bob")
        db.add_comment("bob", 603, "from bob", media_type="movie")
        db.add_comment("ann", 603, "from ann", media_type="movie")
        self.bobs, self.anns = 1, 2
        db.add_comment("bob", 603, "bob replies", parent_id=self.anns)
        self.assertEqual(self.post("/api/block", {"uid": "bob", "on": True}, "ann")[0], 200)

    def test_neither_sees_the_other_anywhere(self):
        for me, them in (("ann", "bob"), ("bob", "ann")):
            with self.subTest(me=me):
                for path in ("/api/feed", "/api/posts?tmdb_id=603&type=movie", "/api/comments?tmdb_id=603", f"/api/users/search?query={them}",
                             "/api/connections", "/api/profile?uid=cat"):
                    self.assertNotIn(f"'{them}'", str(self.get(path, me)), path)
        self.assertEqual(self.call("GET", "/api/profile?uid=ann", user="bob")[0], 404)
        self.assertEqual(self.call("GET", "/api/watchlist?user_id=ann", user="bob")[0], 403)
        page = self.get("/api/profile?uid=bob", "ann")
        self.assertEqual((page["blocked"], "posts" in page), (True, False))

    def test_the_blocked_person_cannot_reach_you(self):
        self.assertEqual(self.post("/api/connections", {"receiver_id": "ann"}, "bob")[0], 403)
        self.assertEqual(self.post("/api/like", {"kind": "commented", "id": self.anns, "on": True}, "bob")[0], 404)
        self.assertEqual(self.post("/api/comments", {"tmdb_id": 603, "content": "hey", "parent_id": self.anns}, "bob")[0], 404)
        self.assertEqual(self.inbox("ann"), [])

    def test_unblocking_does_not_bring_the_friendship_back(self):
        self.post("/api/block", {"uid": "bob", "on": False}, "ann")
        self.assertEqual(self.get("/api/profile?uid=bob", "ann")["state"], None)

    def test_the_blocked_person_cannot_undo_it(self):
        self.post("/api/block", {"uid": "ann", "on": False}, "bob")
        self.assertEqual(self.call("GET", "/api/profile?uid=ann", user="bob")[0], 404)

    def test_i_can_see_who_i_blocked_but_not_who_blocked_me(self):
        self.assertEqual([p["uid"] for p in self.get("/api/blocks", "ann")], ["bob"])
        self.assertEqual(self.get("/api/blocks", "bob"), [])

    def test_you_cannot_block_yourself(self):
        self.assertEqual(self.post("/api/block", {"uid": "ann", "on": True}, "ann")[0], 400)


class ReportTest(SocialTestCase):
    def setUp(self):
        super().setUp()
        self.patch(server, "ADMIN", new="CAT")
        db.add_comment("bob", 603, "horrid words", media_type="movie")

    def test_a_report_reaches_the_owner_once(self):
        body = {"kind": "commented", "id": 1, "reason": "abuse"}
        self.assertEqual([self.post("/api/report", body, "ann")[0] for _ in range(2)], [200, 200])
        self.assertEqual(self.inbox("cat"), [("Report: abuse", 'bob: "horrid words"')])
        self.assertEqual(self.get("/api/notifications", "cat")["items"][0]["url"], "/?tab=admin")
        self.assertEqual(self.inbox("bob"), [])

    def test_people_can_be_reported_too(self):
        self.assertEqual(self.post("/api/report", {"uid": "bob", "reason": "spam"}, "ann")[0], 200)
        self.assertEqual(self.inbox("cat"), [("Report: spam", "bob")])

    def test_bad_reports_are_refused(self):
        for body in ({"kind": "commented", "id": 1, "reason": "<b>"}, {"reason": "spam"}, {"kind": "x", "id": 1, "reason": "spam"}):
            self.assertEqual(self.post("/api/report", body, "ann")[0], 400, body)
        self.assertEqual(self.post("/api/report", {"kind": "commented", "id": 99, "reason": "spam"}, "ann")[0], 404)

    def test_only_the_owner_can_delete_other_peoples_posts(self):
        self.post("/api/comments/delete", {"comment_id": 1}, "ann")
        self.assertIsNotNone(db.get_comment(1))
        self.assertTrue(self.post("/api/user/sync", {}, "cat")[1]["is_admin"])
        self.assertFalse(self.post("/api/user/sync", {}, "ann")[1]["is_admin"])
        self.post("/api/comments/delete", {"comment_id": 1}, "cat")
        self.assertIsNone(db.get_comment(1))

    def test_trying_to_delete_someone_elses_post_leaves_its_replies(self):
        db.add_comment("cat", 603, "a reply", parent_id=1)
        self.post("/api/comments/delete", {"comment_id": 1}, "ann")
        self.assertIsNotNone(db.get_comment(2))


class AdminTest(SocialTestCase):
    def setUp(self):
        super().setUp()
        self.patch(server, "ADMIN", new="cat")
        db.add_comment("bob", 603, "horrid words", media_type="movie")
        for who, reason in (("ann", "abuse"), ("cat", "spam")):
            self.post("/api/report", {"kind": "commented", "id": 1, "reason": reason}, who)
        self.post("/api/report", {"uid": "bob", "reason": "other"}, "ann")

    def reports(self):
        return self.get("/api/admin", "cat")["reports"]

    def test_nobody_else_gets_in(self):
        for user, wanted in (("ann", 403), (None, 401)):
            self.assertEqual(self.call("GET", "/api/admin", user=user)[0], wanted)
            self.assertEqual(self.call("GET", "/api/admin/people", user=user)[0], wanted)
            self.assertEqual(self.call("POST", "/api/admin/report", {"about": "commented:1", "action": "delete"}, user)[0], wanted)
            self.assertEqual(self.call("POST", "/api/admin/close", {"uid": "bob"}, user)[0], wanted)
        self.assertIsNotNone(db.get_comment(1))
        self.assertIsNotNone(db.get_user("bob"))

    def test_nobody_gets_in_when_no_owner_is_set(self):
        self.patch(server, "ADMIN", new="")
        self.assertEqual(self.call("GET", "/api/admin", user="cat")[0], 403)

    def test_reports_about_one_thing_are_one_entry(self):
        found = {r["about"]: r for r in self.reports()}
        self.assertEqual(set(found), {"commented:1", "person:bob"})
        post = found["commented:1"]
        self.assertEqual((sorted(post["reasons"]), post["count"], post["words"], post["url"], post["user"]["display_name"]),
                         (["abuse", "spam"], 2, "horrid words", "/?title=movie-603", "bob"))
        self.assertEqual(found["person:bob"]["url"], "/?person=bob")
        self.assertNotIn("ann", str(self.reports()))  # who reported it isn't needed

    def test_ignoring_a_report_keeps_the_post(self):
        self.assertEqual(self.post("/api/admin/report", {"about": "commented:1", "action": "ignore"}, "cat")[0], 200)
        self.assertEqual([r["about"] for r in self.reports()], ["person:bob"])
        self.assertIsNotNone(db.get_comment(1))

    def test_deleting_the_post_closes_the_report(self):
        self.post("/api/admin/report", {"about": "commented:1", "action": "delete"}, "cat")
        self.assertIsNone(db.get_comment(1))
        self.assertEqual([r["about"] for r in self.reports()], ["person:bob"])

    def test_a_post_already_gone_says_so(self):
        self.post("/api/comments/delete", {"comment_id": 1}, "bob")
        self.assertEqual({r["about"]: r["gone"] for r in self.reports()}, {"commented:1": True, "person:bob": False})
        self.assertEqual(self.post("/api/admin/report", {"about": "commented:1", "action": "delete"}, "cat")[0], 200)

    def test_bad_actions_are_refused(self):
        for body in ({"about": "commented:1", "action": "x"}, {"about": "person:bob", "action": "delete"}, {"action": "ignore"}):
            self.assertEqual(self.post("/api/admin/report", body, "cat")[0], 400, body)

    def test_who_has_signed_up(self):
        db.ensure_bot("vesper", "Vesper", "")
        db._query("UPDATE users SET created_at = '2020-01-01 10:00:00' WHERE uid = 'ann';")
        self.assertEqual(self.get("/api/admin", "cat")["counts"], {"people": 3, "week": 2, "posts": 1})
        people = self.get("/api/admin/people", "cat")
        self.assertEqual((people[-1]["uid"], people[-1]["joined"]), ("ann", "2020-01-01"))
        self.assertEqual({p["uid"]: p["posts"] for p in people}, {"ann": 0, "bob": 1, "cat": 0})
        self.assertEqual(set(people[0]), {"uid", "display_name", "photo_url", "joined", "posts"})
        self.assertEqual([p["uid"] for p in self.get("/api/admin/people?query=BO", "cat")], ["bob"])

    def test_closing_an_account(self):
        token = f"Bearer {auth.start_session('bob')}"
        self.assertEqual(auth.verify_token(token)["uid"], "bob")
        self.assertEqual(self.post("/api/admin/close", {"uid": "bob"}, "cat")[0], 200)
        self.assertIsNone(db.get_user("bob"))
        self.assertEqual(self.reports(), [])
        with self.assertRaises(auth.AuthError):  # signed out everywhere
            auth.verify_token(token)

    def test_the_owner_and_the_bot_cannot_be_closed(self):
        db.ensure_bot("vesper", "Vesper", "")
        for uid, wanted in (("cat", 400), ("vesper", 400), ("nobody", 404), (None, 400)):
            self.assertEqual(self.post("/api/admin/close", {"uid": uid}, "cat")[0], wanted, uid)

    def test_the_owner_cannot_leave_the_name_free_for_someone_else(self):
        db._query("UPDATE users SET password_hash = ? WHERE uid = 'cat';", (auth.hash_password("right one"),))
        self.assertEqual(self.post("/api/account/delete", {"password": "right one"}, "cat")[0], 400)
        self.assertIsNotNone(db.get_user("cat"))


class LeavingTest(SocialTestCase):
    def setUp(self):
        super().setUp()
        self.patch(server, "guesses", new=auth.GuessLimit(tries=3, seconds=60))
        db._query("UPDATE users SET password_hash = ? WHERE uid = 'ann';", (auth.hash_password("right one"),))
        self.befriend("ann", "bob")
        for who in ("ann", "bob"):
            db.add_to_watchlist(FILM, who)
            watching.mark_watched(who, {**FILM, "tmdb_id": 5})
            watching.set_episodes(who, 7, 1, [1, 2], True)
            db.add_rating(who, 603, 4, "", media_type="movie")
        db.add_comment("ann", 603, "ann's post", media_type="movie")
        db.add_comment("bob", 603, "a reply to it", parent_id=1)
        db.add_comment("bob", 604, "bob's own", media_type="movie")
        self.post("/api/like", {"kind": "commented", "id": 3, "on": True}, "ann")
        self.assertEqual(len(self.inbox("bob")), 1)

    def test_the_password_is_needed(self):
        self.assertEqual(self.post("/api/account/delete", {"password": "wrong one"}, "ann")[0], 403)
        self.assertIsNotNone(db.get_user("ann"))

    def test_everything_of_theirs_goes_and_nothing_else(self):
        self.assertEqual(self.post("/api/account/delete", {"password": "right one"}, "ann")[0], 200)
        self.assertIsNone(db.get_user("ann"))
        tables = {"watchlist": "user_id", "watched": "user_id", "episodes": "user_id", "ratings": "user_id", "comments": "user_id", "likes": "user_id",
                  "notifications": "user_id", "sent_alerts": "user_id", "push_subscriptions": "user_id", "connections": "requester_id"}
        for table, column in tables.items():
            self.assertEqual(db._query(f"SELECT COUNT(*) FROM {table} WHERE {column} = 'ann';", fetch=True)[0][0], 0, table)
        self.assertEqual(self.inbox("bob"), [])  # "ann liked your post"
        self.assertEqual([c["content"] for c in db.get_comments(user_id="bob")], ["bob's own"])
        self.assertEqual((len(db.load_watchlist("bob")), len(watching.load_watched("bob")), len(watching.episodes("bob", 7))), (1, 1, 2))


class InviteTest(SocialTestCase):
    NEW = {"username": "Newbie", "password": "long enough", "avatar": "ghost"}

    def code(self, user):
        return self.get("/api/invite", user)["code"]

    def test_signing_up_with_a_link_makes_you_friends(self):
        code = self.code("ann")
        self.assertEqual(self.code("ann"), code)  # the same link every time
        self.assertEqual(self.call("GET", f"/api/invite/from?code={code}"), (200, {"display_name": "ann", "photo_url": ""}))
        uid = self.call("POST", "/api/signup", {**self.NEW, "invite": code})[1]["user"]["uid"]
        self.assertTrue(db.are_connected("ann", uid))
        self.assertEqual(self.inbox("ann"), [("Newbie", "Joined with your link. You're friends now")])

    def test_a_wrong_link_still_lets_them_join(self):
        self.assertEqual(self.call("POST", "/api/signup", {**self.NEW, "invite": "nope"})[0], 200)
        self.assertEqual(self.call("GET", "/api/invite/from?code=nope")[0], 404)

    def test_someone_with_an_account_can_use_it_even_for_a_private_person(self):
        code = self.code("ann")
        db.update_user_settings("ann", is_public=False)
        self.assertEqual(self.post("/api/invite/accept", {"code": code}, "bob")[0], 200)
        self.assertTrue(db.are_connected("ann", "bob"))
        self.assertEqual(self.post("/api/invite/accept", {"code": code}, "ann")[0], 400)

    def test_a_link_does_not_get_past_a_block(self):
        code = self.code("ann")
        self.post("/api/block", {"uid": "bob", "on": True}, "ann")
        self.assertEqual(self.post("/api/invite/accept", {"code": code}, "bob")[0], 404)


class WatchedTest(SocialTestCase):
    def test_watching_takes_it_off_the_list_and_shows_on_my_page(self):
        db.add_to_watchlist(FILM, "ann")
        self.assertEqual(self.post("/api/watched", {"item": FILM, "on": True}, "ann"), (200, {"status": "success", "was_saved": True}))
        self.assertEqual(self.get("/api/watchlist", "ann"), [])
        self.assertEqual([t["title"] for t in self.get("/api/watched", "ann")], ["The Matrix"])
        self.assertEqual([t["tmdb_id"] for t in self.get("/api/profile?uid=ann", "bob")["watched"]], [603])
        self.post("/api/watched", {"item": FILM, "on": False}, "ann")
        self.assertEqual(self.get("/api/watched", "ann"), [])

    def test_a_show_still_running_can_stay_on_the_list(self):
        show = {**FILM, "type": "tv"}
        db.add_to_watchlist(show, "ann")
        self.post("/api/watched", {"item": show, "on": True, "keep": True}, "ann")
        self.assertEqual(len(self.get("/api/watchlist", "ann")), 1)

    def test_a_watched_show_has_its_episodes_ticked(self):
        self.tmdb.return_value = SHOW
        self.post("/api/watched", {"item": {**FILM, "tmdb_id": 7, "type": "tv"}, "on": True}, "ann")
        self.assertEqual(self.get("/api/episodes?tmdb_id=7", "ann"), [[1, 1], [1, 2], [1, 3], [2, 1], [2, 2]])

    def test_a_film_and_a_show_with_one_number_are_separate(self):
        self.post("/api/watched", {"item": FILM, "on": True}, "ann")
        self.post("/api/watched", {"item": {**FILM, "type": "tv"}, "on": True}, "ann")
        self.assertEqual(len(self.get("/api/watched", "ann")), 2)

    def test_friends_see_it_once_in_their_feed(self):
        self.befriend("ann", "bob")
        self.post("/api/watched", {"item": FILM, "on": True}, "ann")
        self.assertEqual([e["kind"] for e in self.get("/api/feed", "bob")], ["watched"])
        self.assertEqual(self.get("/api/feed", "ann"), [])
        self.assertEqual(self.get("/api/feed", "cat"), [])
        db.add_rating("ann", 603, 5, "wow", media_type="movie")
        self.assertEqual([e["kind"] for e in self.get("/api/feed", "bob")], ["rated"])

    def test_bad_items_are_refused(self):
        for item in (None, {}, {**FILM, "tmdb_id": "x"}, {**FILM, "type": "book"}):
            self.assertEqual(self.post("/api/watched", {"item": item, "on": True}, "ann")[0], 400, item)


class SpoilerTest(SocialTestCase):
    def test_posts_carry_the_warning(self):
        self.post("/api/comments", {"tmdb_id": 603, "media_type": "movie", "content": "he dies", "spoiler": True}, "ann")
        self.post("/api/ratings", {"tmdb_id": 603, "media_type": "movie", "score": 4, "review": "twist!", "spoiler": True}, "ann")
        self.post("/api/comments", {"tmdb_id": 603, "media_type": "movie", "content": "nice"}, "ann")
        posts = self.get("/api/posts?tmdb_id=603&type=movie", "bob")
        self.assertEqual({p["text"]: p["spoiler"] for p in posts}, {"he dies": True, "twist!": True, "nice": False})


SHOW = {"name": "Lost", "poster_path": "/l.jpg", "status": "Returning Series",
        "seasons": [{"season_number": 0, "episode_count": 9}, {"season_number": 1, "episode_count": 3}, {"season_number": 2, "episode_count": 5}],
        "last_episode_to_air": {"season_number": 2, "episode_number": 2},
        "next_episode_to_air": {"season_number": 2, "episode_number": 3, "air_date": "2026-08-01"}}


class EpisodeRuleTest(unittest.TestCase):
    def test_what_comes_next(self):
        for done, wanted in (([(1, 1)], (1, 2)), ([(1, 3)], (2, 1)), ([(1, 1), (2, 1)], (2, 2)), ([(2, 2)], None), ([(0, 1)], (1, 1))):
            self.assertEqual(titles.next_episode(SHOW, done), wanted, done)

    def test_how_far_behind(self):
        for done, wanted in (([(1, 1)], 4), ([(1, 3)], 2), ([(2, 2)], 0)):
            self.assertEqual(titles.episodes_behind(SHOW, done), wanted, done)

    def test_a_show_we_know_little_about(self):
        self.assertIsNone(titles.next_episode({}, [(1, 1)]))
        self.assertEqual(titles.episodes_behind({"last_episode_to_air": None, "seasons": None}, [(1, 1)]), 0)


class EpisodeTest(SocialTestCase):
    def tick(self, season, episodes, on=True, user="ann"):
        return self.post("/api/episodes", {"tmdb_id": 7, "season": season, "episodes": episodes, "on": on}, user)

    def test_ticking_and_unticking(self):
        self.assertEqual(self.tick(1, [1, 2, 2])[0], 200)
        self.tick(1, [2], on=False)
        self.assertEqual(self.get("/api/episodes?tmdb_id=7", "ann"), [[1, 1]])
        self.assertEqual(self.get("/api/episodes?tmdb_id=7", "bob"), [])

    def test_bad_ticks_are_refused(self):
        for season, episodes in ((1, "1"), (1, []), (1, ["x"]), (1, list(range(3000))), ("x", [1]), (1, [True])):
            self.assertEqual(self.tick(season, episodes)[0], 400)

    def test_keep_watching_names_the_next_one(self):
        self.tick(1, [1, 2, 3])
        self.tmdb.return_value = SHOW
        self.assertEqual(self.get("/api/keep-watching", "ann"),
                         [{"tmdb_id": 7, "type": "tv", "title": "Lost", "poster_path": "/l.jpg", "season": 2, "episode": 1}])
        self.tick(2, [1, 2])
        self.assertEqual(self.get("/api/keep-watching", "ann"), [])

    def test_no_alert_for_a_show_you_are_far_behind_on(self):
        db.add_to_watchlist({**FILM, "tmdb_id": 7, "type": "tv", "title": "Lost"}, "ann")
        today = checker.date.today().isoformat()
        show = {**SHOW, "next_episode_to_air": {"season_number": 2, "episode_number": 3, "air_date": today}}
        self.patch(checker, "_tmdb", return_value=show)
        self.tick(1, [1])
        self.assertEqual(checker.check_releases_for_user("ann"), 0)
        self.tick(1, [2, 3])
        self.assertEqual(checker.check_releases_for_user("ann"), 1)


class TogetherTest(SocialTestCase):
    def setUp(self):
        super().setUp()
        self.befriend("ann", "bob")

    def ask(self, me, other, action="ask", item=FILM):
        return self.post("/api/together", {"item": item, "uid": other, "action": action}, me)

    def seen(self, me):
        return self.get("/api/together?tmdb_id=603&type=movie", me)

    def test_asking_and_saying_yes(self):
        db.add_to_watchlist(FILM, "bob")
        self.assertEqual([(f["uid"], f["saved"], f["plan"]) for f in self.seen("ann")], [("bob", True, None)])
        self.assertEqual(self.ask("ann", "bob")[0], 200)
        self.ask("ann", "bob")
        self.assertEqual(self.inbox("bob"), [("ann", "Wants to watch The Matrix with you")])
        self.assertEqual((self.seen("ann")[0]["plan"], self.seen("bob")[0]["plan"]), ("sent", "received"))
        self.assertEqual(self.ask("bob", "ann", "yes")[0], 200)
        self.assertEqual((self.seen("ann")[0]["plan"], self.seen("bob")[0]["plan"]), ("yes", "yes"))
        self.assertEqual(self.inbox("ann"), [("bob", "Is in for The Matrix")])
        self.assertEqual([len(db.load_watchlist(u)) for u in ("ann", "bob")], [1, 1])  # so both get the alert

    def test_only_friends_and_only_the_one_asked(self):
        self.assertEqual(self.ask("ann", "cat")[0], 403)
        self.ask("ann", "bob")
        self.assertEqual(self.ask("ann", "bob", "yes")[0], 404)
        self.assertEqual(self.ask("cat", "ann", "yes")[0], 403)

    def test_saying_no_is_quiet(self):
        self.ask("ann", "bob")
        self.ask("bob", "ann", "no")
        self.assertEqual((self.seen("bob")[0]["plan"], self.inbox("ann")), (None, []))

    def test_the_release_alert_says_who_with(self):
        self.ask("ann", "bob")
        self.ask("bob", "ann", "yes")
        self.patch(checker, "release_dates", return_value=[("Cinema Release", checker.date.today().isoformat(), False)])
        checker.check_releases_for_user("ann")
        self.assertIn(("The Matrix", "Out today: Cinema Release. You're watching with bob"), self.inbox("ann"))

    def test_pick_for_us(self):
        old = lambda n: {**FILM, "tmdb_id": n, "title": f"Film {n}"}
        for uid, ids in (("ann", (1, 2, 3)), ("bob", (2, 3, 4))):
            for n in ids:
                db.add_to_watchlist(old(n), uid)
        db.add_to_watchlist({**old(9), "release_year": "2999"}, "ann")
        watching.mark_watched("bob", old(3), keep=True)
        picks = self.get("/api/pick?uid=bob", "ann")
        self.assertEqual((picks[0]["tmdb_id"], picks[0]["from"]), (2, "both"))
        self.assertEqual({p["tmdb_id"]: p["from"] for p in picks[1:]}, {1: "me", 4: "them"})
        self.assertEqual(self.call("GET", "/api/pick?uid=cat", user="ann")[0], 403)


class PreviewTest(SocialTestCase):
    def test_a_shared_title_shows_its_name_and_poster(self):
        self.tmdb.return_value = {"title": 'Tom & "Jerry" <b>', "poster_path": "/tj.jpg", "overview": "Cat, mouse.", "release_date": "2021-02-10"}
        page = self.call("GET", "/t/movie-603")[1]
        self.assertIn('<meta property="og:title" content="Tom &amp; &quot;Jerry&quot; &lt;b&gt; (2021)">', page)
        self.assertIn('<meta property="og:image" content="https://image.tmdb.org/t/p/w500/tj.jpg">', page)
        self.assertIn('id="mainAppView"', page)

    def test_a_shared_invite_names_the_person(self):
        code = self.get("/api/invite", "ann")["code"]
        self.assertIn('content="ann invited you to Vesper"', self.call("GET", f"/join/{code}")[1])

    def test_pages_without_a_poster_show_the_logo(self):
        logo = '<meta property="og:image" content="https://vesper.example/images/preview.png">'
        self.assertTrue(os.path.isfile(os.path.join(server.WEB_DIR, "images", "preview.png")))
        server._packed.cache_clear()
        self.addCleanup(server._packed.cache_clear)
        with mock.patch.dict(os.environ, {"RENDER_EXTERNAL_URL": "https://vesper.example/"}):
            code = self.get("/api/invite", "ann")["code"]
            for path in ("/", f"/join/{code}", "/join/nope", "/about", "/terms", "/privacy"):
                self.assertEqual(self.call("GET", path)[1].count(logo), 1, path)
            self.tmdb.return_value = {"title": "Dune", "poster_path": "/d.jpg"}
            self.assertNotIn("preview.png", self.call("GET", "/t/movie-603")[1])
            self.tmdb.side_effect = OSError
            self.assertIn(logo, self.call("GET", "/t/movie-603")[1])

    def test_a_bad_link_or_no_tmdb_still_opens_the_app(self):
        self.tmdb.side_effect = OSError
        for path in ("/t/movie-603", "/join/nope", "/"):
            status, page = self.call("GET", path)
            self.assertEqual((status, page.count('property="og:title"')), (200, 1), path)
        self.assertEqual(self.call("GET", "/t/../python/server.py")[0], 404)


if __name__ == "__main__":
    unittest.main()
