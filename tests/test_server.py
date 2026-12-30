import json
import os
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from unittest import mock

from tests.helpers import DbTestCase, db
import auth
import server


def fake_verify(header):
    if not header or not header.startswith("Bearer "):
        raise auth.AuthError("no")
    uid = header[7:]
    return {"uid": uid}


class ServerTestCase(DbTestCase):
    def setUp(self):
        super().setUp()
        for uid in ("ann", "bob", "cat"):
            self.add_user(uid)
            db.save_subscription(uid, f"https://fcm.googleapis.com/fcm/send/{uid}", "p", "a")
        self.send = self.patch(server.alerts.push, "send", return_value="sent")
        self.patch(server, "verify_token", side_effect=fake_verify)
        self.tmdb = self.patch(server, "tmdb_get", return_value={"results": []})
        self.httpd = server.make_server("127.0.0.1", 0)
        threading.Thread(target=self.httpd.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def patch(self, target, name, **kw):
        p = mock.patch.object(target, name, **kw)
        self.addCleanup(p.stop)
        return p.start()

    def call(self, method, path, body=None, user=None, headers=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.httpd.server_address[1]}{path}", method=method,
            data=None if body is None else json.dumps(body).encode(), headers=headers or {})
        if user:
            req.add_header("Authorization", f"Bearer {user}")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                self.headers, status, raw = r.headers, r.status, r.read()
        except urllib.error.HTTPError as e:
            self.headers, status, raw = e.headers, e.code, e.read()
        try:
            return status, json.loads(raw)
        except ValueError:
            return status, raw.decode()


class AccountTest(ServerTestCase):
    NEW = {"username": "Efua_1", "password": "long enough", "avatar": "ghost", "country": "GH"}

    def setUp(self):
        super().setUp()
        self.patch(server, "verify_token", side_effect=auth.verify_token)
        self.patch(server, "guesses", new=auth.GuessLimit(tries=3, seconds=60))

    def test_sign_up_sign_out_and_back_in(self):
        status, first = self.call("POST", "/api/signup", self.NEW)
        self.assertEqual(status, 200)
        self.assertEqual((first["user"]["display_name"], first["user"]["photo_url"], first["user"]["country"]),
                         ("Efua_1", "/images/avatars/ghost.svg", "GH"))
        self.assertNotIn("password", str(first).lower())
        self.assertEqual(self.call("POST", "/api/user/sync", {}, first["token"])[1]["uid"], first["user"]["uid"])
        self.call("POST", "/api/logout", {}, first["token"])
        self.assertEqual(self.call("POST", "/api/user/sync", {}, first["token"])[0], 401)
        status, again = self.call("POST", "/api/login", {"username": " efua_1 ", "password": "long enough"})
        self.assertEqual((status, again["user"]["uid"]), (200, first["user"]["uid"]))

    def test_names_are_taken_whatever_their_case(self):
        self.call("POST", "/api/signup", self.NEW)
        status, reply = self.call("POST", "/api/signup", {**self.NEW, "username": "EFUA_1"})
        self.assertEqual((status, reply["error"]), (409, "That username is taken."))

    def test_bad_details_are_refused(self):
        for change in ({"username": "a b"}, {"username": None}, {"password": "short"}, {"password": 12345678},
                       {"avatar": "../x"}, {"avatar": None}, {"avatar": ["ghost"]}):
            with self.subTest(change=change):
                self.assertEqual(self.call("POST", "/api/signup", {**self.NEW, **change})[0], 400)

    def test_wrong_name_and_wrong_password_look_the_same(self):
        self.call("POST", "/api/signup", self.NEW)
        wrong = [self.call("POST", "/api/login", {"username": n, "password": "not this one"}) for n in ("Efua_1", "nobody")]
        self.assertEqual(wrong[0], wrong[1])
        self.assertEqual(wrong[0][0], 403)
        self.assertEqual(self.call("POST", "/api/login", {"username": [], "password": {}})[0], 403)

    def test_guessing_is_slowed_down(self):
        self.call("POST", "/api/signup", self.NEW)
        tries = [self.call("POST", "/api/login", {"username": "efua_1", "password": f"guess number {i}"})[0] for i in range(4)]
        self.assertEqual(tries, [403, 403, 403, 429])

    def recover(self, code, name="efua_1", password="brand new one"):
        return self.call("POST", "/api/recover", {"username": name, "code": code, "password": password})

    def test_a_recovery_code_sets_a_new_password_once(self):
        first = self.call("POST", "/api/signup", self.NEW)[1]
        code = first["recovery_code"]
        self.assertRegex(code, r"^[A-Z2-9]{4}(-[A-Z2-9]{4}){3}$")
        self.assertNotIn(code.replace("-", ""), str(db._query("SELECT * FROM users;", fetch=True)).replace("-", ""))
        status, back = self.recover(f" {code.lower().replace('-', ' ')} ")
        self.assertEqual((status, back["user"]["uid"]), (200, first["user"]["uid"]))
        self.assertNotEqual(back["recovery_code"], code)
        self.assertEqual(self.call("POST", "/api/user/sync", {}, first["token"])[0], 401)  # signed out elsewhere
        self.assertEqual(self.call("POST", "/api/user/sync", {}, back["token"])[0], 200)
        self.assertEqual(self.call("POST", "/api/login", {"username": "efua_1", "password": "long enough"})[0], 403)
        self.assertEqual(self.call("POST", "/api/login", {"username": "efua_1", "password": "brand new one"})[0], 200)
        self.assertEqual(self.recover(code)[0], 403)

    def test_wrong_recovery_codes_are_refused_then_slowed_down(self):
        code = self.call("POST", "/api/signup", self.NEW)[1]["recovery_code"]
        self.assertEqual(self.recover(code, password="short")[0], 400)
        self.assertEqual([self.recover(c)[0] for c in ("AAAA-AAAA-AAAA-AAAA", None, ["x"], code)], [403, 403, 403, 429])
        self.assertEqual(self.recover(code, name="nobody")[0], 403)
        # Someone guessing codes can't stop the owner signing in
        self.assertEqual(self.call("POST", "/api/login", {"username": "efua_1", "password": "long enough"})[0], 200)

    def test_accounts_without_a_code_cannot_be_recovered(self):
        for code in ("", None, "None"):
            self.assertEqual(self.recover(code, name="ann")[0], 403)

    def test_a_new_code_needs_the_password_and_replaces_the_old_one(self):
        first = self.call("POST", "/api/signup", self.NEW)[1]
        ask = lambda password: self.call("POST", "/api/recovery-code", {"password": password}, first["token"])
        self.assertEqual(ask("not this one")[0], 403)
        status, reply = ask("long enough")
        self.assertEqual(status, 200)
        self.assertEqual(self.recover(first["recovery_code"])[0], 403)
        self.assertEqual(self.recover(reply["recovery_code"])[0], 200)

    def test_changing_avatar(self):
        token = self.call("POST", "/api/signup", self.NEW)[1]["token"]
        self.assertEqual(self.call("POST", "/api/user/settings", {"avatar": "robot"}, token)[1]["photo_url"], "/images/avatars/robot.svg")
        self.assertEqual(self.call("POST", "/api/user/settings", {"onboarded": True}, token)[1]["photo_url"], "/images/avatars/robot.svg")
        self.assertEqual(self.call("POST", "/api/user/settings", {"avatar": "https://evil.test/x.png"}, token)[0], 400)

    def test_every_avatar_has_a_picture(self):
        folder = os.path.join(server.WEB_DIR, "images", "avatars")
        self.assertEqual({f[:-4] for f in os.listdir(folder)}, set(server.AVATARS) | {"person", "vesper"})

    def test_nobody_can_wear_the_bots_picture(self):
        self.assertEqual(self.call("POST", "/api/signup", {**self.NEW, "avatar": "vesper"})[0], 400)
        token = self.call("POST", "/api/signup", self.NEW)[1]["token"]
        self.assertEqual(self.call("POST", "/api/user/settings", {"avatar": "vesper"}, token)[0], 400)


class SignInTest(ServerTestCase):
    def test_private_endpoints_need_a_token(self):
        calls = [("GET", p) for p in (
            "/api/watchlist?user_id=ann", "/api/user/profile?uid=ann", "/api/users/search", "/api/connections?user_id=ann",
            "/api/ratings?tmdb_id=1", "/api/comments?tmdb_id=1", "/api/reminders?user_id=ann",
            "/api/user/activity?user_id=ann", "/api/upcoming", "/api/for-you", "/api/feed",
            "/api/notifications", "/api/push/key", "/api/posts?tmdb_id=1&type=tv", "/api/requests", "/api/blocks", "/api/invite",
            "/api/watched", "/api/episodes?tmdb_id=1", "/api/keep-watching", "/api/together?tmdb_id=1&type=tv", "/api/pick")]
        calls += [("POST", p) for p in (
            "/api/user/sync", "/api/user/settings", "/api/push/subscribe", "/api/push/unsubscribe", "/api/push/test",
            "/api/notifications/read", "/api/like", "/api/watchlist", "/api/watchlist/remove",
            "/api/connections", "/api/block", "/api/report", "/api/invite/accept", "/api/account/delete", "/api/watched", "/api/episodes",
            "/api/together", "/api/ratings", "/api/comments", "/api/ratings/delete", "/api/comments/delete",
            "/api/reminders", "/api/reminders/update", "/api/reminders/delete", "/api/logout", "/api/recovery-code")]
        calls += [("DELETE", p + "?user_id=ann&tmdb_id=1&rating_id=1&comment_id=1&reminder_id=1") for p in (
            "/api/watchlist", "/api/ratings", "/api/comments", "/api/reminders")]
        for method, path in calls:
            with self.subTest(method=method, path=path):
                status, _ = self.call(method, path, {"uid": "ann", "user_id": "ann"} if method == "POST" else None)
                self.assertEqual(status, 401)

    def test_title_browsing_needs_no_token(self):
        for path in ("/api/discover", "/api/search?query=x", "/api/details?type=tv&id=1", "/api/recommendations?type=movie&id=1"):
            self.assertEqual(self.call("GET", path)[0], 200)

    def test_sync_uses_the_token_not_the_body(self):
        status, me = self.call("POST", "/api/user/sync", {"uid": "ann", "email": "evil@x.test"}, user="bob")
        self.assertEqual((status, me["uid"], me["email"]), (200, "bob", "bob@example.test"))

    def test_sync_fills_in_a_missing_country_but_keeps_a_chosen_one(self):
        self.assertEqual(self.call("POST", "/api/user/sync", {"country": "GH"}, "ann")[1]["country"], "GH")
        self.call("POST", "/api/user/settings", {"country": "GB"}, "ann")
        self.assertEqual(self.call("POST", "/api/user/sync", {"country": "GH"}, "ann")[1]["country"], "GB")
        self.assertEqual(self.call("POST", "/api/user/settings", {"is_public": False}, "ann")[1]["country"], "GB")

    def test_anything_but_a_country_code_is_ignored(self):
        for bad in ("gb", "GBR", "", 5, None, ["GB"], "G\u0392", "GB\n"):
            self.assertIsNone(self.call("POST", "/api/user/sync", {"country": bad}, "ann")[1]["country"], bad)
            self.assertEqual(self.call("POST", "/api/user/settings", {"country": bad}, "ann")[0], 200, bad)
            self.assertIsNone(db.get_user("ann")["country"])

    def test_coming_up_uses_my_country(self):
        db.add_to_watchlist({"tmdb_id": 5, "title": "Film", "type": "movie"}, "ann")
        db.update_user_settings("ann", country="GB")
        server.titles.clear_cache()
        day = lambda n: str((datetime.now(timezone.utc) + timedelta(days=n)).date())
        self.tmdb.return_value = {"release_dates": {"results": [
            {"iso_3166_1": c, "release_dates": [{"type": 3, "release_date": day(n)}]} for c, n in (("US", 2), ("GB", 9))]}}
        self.assertEqual(self.call("GET", "/api/upcoming", user="ann")[1][0]["date"], day(9))


class ProfilePageTest(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.call("POST", "/api/watchlist", {"item": {"tmdb_id": 1, "title": "Dune", "type": "movie"}}, "bob")
        self.call("POST", "/api/comments", {"tmdb_id": 1, "media_type": "movie", "content": "from bob"}, "bob")
        self.call("POST", "/api/comments", {"tmdb_id": 1, "media_type": "movie", "content": "from cat"}, "cat")
        post = [p for p in self.call("GET", "/api/posts?tmdb_id=1&type=movie", user="ann")[1] if p["text"] == "from cat"][0]
        self.call("POST", "/api/like", {"kind": "commented", "id": post["id"], "on": True}, "bob")

    def page(self, uid, viewer="ann"):
        return self.call("GET", f"/api/profile?uid={uid}", user=viewer)

    def test_a_profile_has_posts_likes_and_films(self):
        status, page = self.page("bob")
        self.assertEqual(status, 200)
        self.assertEqual((page["user"]["display_name"], page["friends"], page["is_friend"], page["is_me"]), ("bob", 0, False, False))
        self.assertEqual([p["text"] for p in page["posts"]], ["from bob"])
        self.assertEqual([(p["text"], p["user"]["display_name"]) for p in page["likes"]], [("from cat", "cat")])
        self.assertEqual([f["title"] for f in page["films"]], ["Dune"])
        self.assertNotIn("example.test", json.dumps(page))

    def test_mine_is_the_default(self):
        page = self.call("GET", "/api/profile", user="bob")[1]
        self.assertEqual((page["user"]["uid"], page["is_me"]), ("bob", True))

    def test_a_private_profile_shows_only_a_name_until_you_are_friends(self):
        self.befriend("bob", "cat")
        db.update_user_settings("bob", is_public=False)
        page = self.page("bob")[1]
        self.assertTrue(page["private"])
        self.assertEqual(set(page), {"user", "is_me", "is_friend", "private", "state"})
        self.assertEqual(set(page["user"]), {"uid", "display_name", "photo_url"})
        page = self.page("bob", "cat")[1]
        self.assertEqual((page["is_friend"], page["friends"], len(page["posts"])), (True, 1, 1))

    def test_nobody_there(self):
        self.assertEqual(self.page("nobody")[0], 404)
        self.assertEqual(self.call("GET", "/api/profile?uid=bob")[0], 401)


class IsolationTest(ServerTestCase):
    def test_nobody_can_act_as_someone_else(self):
        as_ann = {"user_id": "ann", "uid": "ann", "requester_id": "ann"}
        hdr = {"X-User-Id": "ann"}
        self.call("POST", "/api/watchlist", {**as_ann, "item": {"tmdb_id": 5, "title": "X"}}, "bob", hdr)
        self.call("POST", "/api/ratings", {**as_ann, "tmdb_id": 5, "score": 1}, "bob")
        self.call("POST", "/api/comments", {**as_ann, "tmdb_id": 5, "content": "hi"}, "bob")
        self.call("POST", "/api/user/settings", {**as_ann, "is_public": False}, "bob")
        self.call("POST", "/api/reminders", {**as_ann, "tmdb_id": 5, "media_title": "X", "remind_at": "2030-01-01T00:00Z"}, "bob")
        self.call("POST", "/api/connections", {**as_ann, "receiver_id": "cat"}, "bob")
        self.assertEqual(db.load_watchlist("ann"), [])
        self.assertEqual(db.get_user_activity("ann"), {"ratings": [], "comments": []})
        self.assertTrue(db.get_user("ann")["is_public"])
        self.assertEqual(db.get_user_reminders("ann"), [])
        self.assertFalse(db.are_connected("ann", "cat"))
        self.assertEqual(len(db.load_watchlist("bob")), 1)
        self.assertEqual(db.connection_state("bob", "cat"), "sent")

    def test_nobody_can_delete_someone_elses_things(self):
        db.add_to_watchlist({"tmdb_id": 5, "title": "X"}, "ann")
        db.add_rating("ann", 5, 4, "good")
        db.add_comment("ann", 5, "hello")
        rid = db.add_custom_reminder("ann", 5, "X", "movie", "", "2030-01-01T00:00Z")["id"]
        self.call("DELETE", "/api/watchlist?user_id=ann&tmdb_id=5", user="bob")
        self.call("POST", "/api/watchlist/remove", {"user_id": "ann", "tmdb_id": 5}, "bob")
        self.call("DELETE", "/api/ratings?user_id=ann&rating_id=1", user="bob")
        self.call("DELETE", "/api/comments?user_id=ann&comment_id=1", user="bob")
        self.call("DELETE", f"/api/reminders?user_id=ann&reminder_id={rid}", user="bob")
        status, _ = self.call("POST", "/api/reminders/update",
                              {"user_id": "ann", "reminder_id": rid, "remind_at": "2031-01-01T00:00Z"}, "bob")
        self.assertEqual(status, 404)
        self.assertEqual(len(db.load_watchlist("ann")), 1)
        self.assertEqual([len(v) for v in db.get_user_activity("ann").values()], [1, 1])
        self.assertEqual(db.get_user_reminders("ann")[0]["remind_at"], "2030-01-01T00:00:00Z")

    def test_watchlist_visibility(self):
        db.add_to_watchlist({"tmdb_id": 5, "title": "X"}, "ann")
        self.assertEqual(len(self.call("GET", "/api/watchlist?user_id=ann", user="bob")[1]), 1)
        db.update_user_settings("ann", is_public=False)
        self.assertEqual(self.call("GET", "/api/watchlist?user_id=ann", user="bob")[0], 403)
        self.assertEqual(self.call("GET", "/api/watchlist", user="ann")[0], 200)
        self.assertEqual(self.call("POST", "/api/connections", {"receiver_id": "ann"}, "bob")[0], 403)

    def test_responses_never_hold_another_users_email_or_device(self):
        self.befriend("ann", "bob")
        db.add_rating("ann", 5, 4, "good")
        db.add_comment("ann", 5, "hello", target_user_id="bob")
        secret = db.get_subscriptions("ann")[0]["endpoint"]
        for path in ("/api/users/search?query=ann", "/api/connections", "/api/ratings?tmdb_id=5",
                     "/api/comments?tmdb_id=5", "/api/user/profile?uid=ann", "/api/watchlist?user_id=ann"):
            text = json.dumps(self.call("GET", path, user="bob")[1])
            self.assertNotIn(secret, text, path)
            self.assertNotIn("ann@example.test", text, path)


class SafetyTest(ServerTestCase):
    def test_bad_input_is_a_400(self):
        for path in ("/api/details?type=../x&id=1", "/api/details?type=movie&id=1/../2", "/api/recommendations?type=movie&id=x"):
            self.assertEqual(self.call("GET", path)[0], 400)
        self.assertEqual(self.call("POST", "/api/ratings", {"tmdb_id": 5, "score": 99}, "ann")[0], 400)
        self.assertEqual(self.call("POST", "/api/reminders",
                                   {"tmdb_id": 5, "media_title": "X", "remind_at": "soon"}, "ann")[0], 400)
        self.assertEqual(self.call("POST", "/api/watchlist", [], "ann")[0], 400)

    def test_no_open_cross_origin_header(self):
        self.call("GET", "/api/discover")
        self.assertIsNone(self.headers["Access-Control-Allow-Origin"])

    def test_errors_hide_details(self):
        self.tmdb.side_effect = RuntimeError("https://x?api_key=SECRET")
        status, body = self.call("GET", "/api/discover")
        self.assertEqual(status, 502)
        self.assertNotIn("SECRET", json.dumps(body))

    def test_slow_request_does_not_block_others(self):
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def slow(*a, **k):
            entered.set()
            release.wait(5)
            return {"results": []}
        self.tmdb.side_effect = slow
        t = threading.Thread(target=self.call, args=("GET", "/api/discover"))
        t.start()
        self.assertTrue(entered.wait(2))
        self.assertEqual(self.call("GET", "/api/watchlist", user="ann")[0], 200)
        self.assertFalse(release.is_set())
        release.set()
        t.join()


class PushTest(ServerTestCase):
    def test_adding_a_title_does_not_push_to_yourself(self):
        self.assertEqual(self.call("POST", "/api/watchlist", {"item": {"tmdb_id": 5, "title": "X"}}, "ann")[0], 200)
        self.send.assert_not_called()

    def test_friend_push_goes_to_their_device_once(self):
        for _ in range(2):
            self.call("POST", "/api/connections", {"receiver_id": "bob"}, "ann")
        self.assertEqual([c.args[0]["endpoint"] for c in self.send.call_args_list], ["https://fcm.googleapis.com/fcm/send/bob"])

    def test_strangers_cannot_push_to_private_people(self):
        db.update_user_settings("bob", is_public=False)
        self.call("POST", "/api/watchlist", {"item": {"tmdb_id": 5, "title": "X"}, "copied_from_uid": "bob"}, "ann")
        self.call("POST", "/api/comments", {"tmdb_id": 5, "content": "hi", "target_user_id": "bob"}, "ann")
        self.send.assert_not_called()

    def test_reminder_marked_sent_only_after_delivery(self):
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        db.add_custom_reminder("ann", 5, "X", "movie", "", past)
        self.send.return_value = "failed"
        self.assertEqual(server.process_pending_reminders(), 0)
        self.assertEqual(len(db.get_user_reminders("ann")), 1)
        self.send.return_value = "sent"
        self.assertEqual(server.process_pending_reminders(), 1)
        self.assertEqual(server.process_pending_reminders(), 0)
        self.assertEqual(db.get_user_reminders("ann"), [])

    def test_reminder_edited_by_its_owner(self):
        rid = db.add_custom_reminder("ann", 5, "X", "movie", "", "2030-01-01T00:00Z")["id"]
        status, _ = self.call("POST", "/api/reminders/update",
                              {"reminder_id": rid, "remind_at": "2031-01-01T02:00:00+02:00", "note": "n"}, "ann")
        self.assertEqual(status, 200)
        self.assertEqual(db.get_user_reminders("ann")[0]["remind_at"], "2031-01-01T00:00:00Z")


class ListsTest(ServerTestCase):
    def test_lists_are_built_from_my_titles_only(self):
        db.add_to_watchlist({"tmdb_id": 5, "title": "Mine", "type": "tv"}, "ann")
        db.add_to_watchlist({"tmdb_id": 6, "title": "Theirs", "type": "tv"}, "bob")
        server.titles.clear_cache()
        soon = str((datetime.now(timezone.utc) + timedelta(days=2)).date())
        self.tmdb.return_value = {"next_episode_to_air": {"air_date": soon, "season_number": 1, "episode_number": 1},
                                  "results": [{"id": 9, "name": "New"}]}
        status, soon_list = self.call("GET", "/api/upcoming", user="ann")
        self.assertEqual((status, [i["title"] for i in soon_list]), (200, ["Mine"]))
        status, for_you = self.call("GET", "/api/for-you", user="ann")
        self.assertEqual((status, for_you[0]["id"], for_you[0]["because"]), (200, 9, ["Mine"]))

    def test_upcoming_asks_only_for_films_not_out_yet(self):
        self.call("GET", "/api/discover?category=upcoming")
        self.assertEqual(self.tmdb.call_args.kwargs["primary_release_date.gte"], str(datetime.now(timezone.utc).date()))

    def test_details_ask_for_watch_providers(self):
        self.call("GET", "/api/details?type=tv&id=1")
        self.assertIn("watch/providers", self.tmdb.call_args.kwargs["append_to_response"])

    def test_reminder_push_opens_the_title(self):
        db.add_custom_reminder("ann", 5, "X", "tv", "", "2020-01-01T00:00Z")
        server.process_pending_reminders()
        self.assertEqual(self.send.call_args.args[1]["url"], "/?title=tv-5")


class DeviceTest(ServerTestCase):
    SUB = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {"p256dh": "B" * 87, "auth": "a" * 22}}

    def setUp(self):
        super().setUp()
        for uid in ("ann", "bob"):
            db.delete_subscription(db.get_subscriptions(uid)[0]["endpoint"], uid)

    def test_only_known_push_services_are_accepted(self):
        for endpoint in ("http://fcm.googleapis.com/x", "https://127.0.0.1/x", "https://evil.test/x", "https://fcm.googleapis.com.evil.test/x",
                         "https://u@fcm.googleapis.com/x", "https://fcm.googleapis.com:22/x", "", None, 5):
            with self.subTest(endpoint=endpoint):
                self.assertEqual(self.call("POST", "/api/push/subscribe", {**self.SUB, "endpoint": endpoint}, "ann")[0], 400)
        self.assertEqual(self.call("POST", "/api/push/subscribe", {**self.SUB, "keys": "x"}, "ann")[0], 400)
        self.assertEqual(self.call("POST", "/api/push/subscribe", self.SUB, "ann")[0], 200)

    def test_a_device_belongs_to_whoever_signed_in_last(self):
        self.call("POST", "/api/push/subscribe", self.SUB, "ann")
        self.call("POST", "/api/push/subscribe", self.SUB, "bob")
        self.assertEqual((len(db.get_subscriptions("ann")), len(db.get_subscriptions("bob"))), (0, 1))
        self.call("POST", "/api/push/unsubscribe", {"endpoint": self.SUB["endpoint"]}, "ann")
        self.assertEqual(len(db.get_subscriptions("bob")), 1)
        self.call("POST", "/api/push/unsubscribe", {"endpoint": self.SUB["endpoint"]}, "bob")
        self.assertEqual(db.get_subscriptions("bob"), [])

    def test_key_stays_the_same(self):
        first = self.call("GET", "/api/push/key", user="ann")[1]["key"]
        self.assertEqual(len(first), 87)
        self.assertEqual(self.call("GET", "/api/push/key", user="bob")[1]["key"], first)

    def test_test_push_reports_failure(self):
        self.assertEqual(self.call("POST", "/api/push/test", {}, "ann")[0], 502)
        self.call("POST", "/api/push/subscribe", self.SUB, "ann")
        with mock.patch.object(server.alerts.push, "send", return_value="sent"):
            self.assertEqual(self.call("POST", "/api/push/test", {}, "ann")[0], 200)
        self.assertEqual(self.call("GET", "/api/notifications", user="ann")[1]["items"], [])


class InboxTest(ServerTestCase):
    def test_each_person_reads_only_their_own(self):
        self.call("POST", "/api/connections", {"receiver_id": "bob"}, "ann")
        box = self.call("GET", "/api/notifications", user="bob")[1]
        self.assertEqual((box["unread"], box["items"][0]["url"]), (1, "/?tab=friends"))
        last = box["items"][0]["id"]
        self.assertEqual(self.call("GET", "/api/notifications", user="ann")[1], {"items": [], "unread": 0})
        self.call("POST", "/api/notifications/read", {"up_to": last}, "ann")
        self.assertEqual(self.call("GET", "/api/notifications", user="bob")[1]["unread"], 1)
        server.alerts.deliver("bob", "Newer", "arrived meanwhile")
        self.call("POST", "/api/notifications/read", {"up_to": last}, "bob")
        self.assertEqual(self.call("GET", "/api/notifications", user="bob")[1]["unread"], 1)


class FeedTest(ServerTestCase):
    def save(self, user, *ids):
        for i in ids:
            db.add_to_watchlist({"tmdb_id": i, "type": "movie", "title": f"T{i}"}, user)

    def test_shows_friends_only_and_groups_saves(self):
        self.befriend("ann", "bob")
        self.save("bob", 1, 2, 3)
        self.save("cat", 9)
        self.save("ann", 8)
        feed = self.call("GET", "/api/feed", user="ann")[1]
        self.assertEqual(len(feed), 1)
        self.assertEqual((feed[0]["user"]["display_name"], feed[0]["kind"]), ("bob", "saved"))
        self.assertEqual({t["tmdb_id"] for t in feed[0]["titles"]}, {1, 2, 3})
        self.assertEqual(self.call("GET", "/api/feed", user="cat")[1], [])

    def test_ratings_and_comments_carry_a_title_but_no_private_fields(self):
        self.tmdb.return_value = {"title": "Heat", "poster_path": "/h.jpg"}
        self.befriend("bob", "ann")
        db.add_rating("bob", 5001, 4, "Great")
        db.add_comment("bob", 5001, "Again?")
        feed = self.call("GET", "/api/feed", user="ann")[1]
        self.assertEqual({(e["kind"], e["text"], e["titles"][0]["title"]) for e in feed},
                         {("rated", "Great", "Heat"), ("commented", "Again?", "Heat")})
        self.assertNotIn("example.test", json.dumps(feed))


class PostTest(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.tmdb.side_effect = lambda path, **k: {"title": "Mirror"} if path.startswith("movie/") else {"name": "Breaking Bad"}
        self.befriend("bob", "ann")
        self.send.reset_mock()

    def feed(self, user):
        return self.call("GET", "/api/feed", user=user)[1]

    def test_a_post_about_a_show_is_not_mistaken_for_a_film(self):
        self.call("POST", "/api/comments", {"tmdb_id": 7001, "media_type": "tv", "content": "wow"}, "bob")
        self.call("POST", "/api/ratings", {"tmdb_id": 7001, "media_type": "tv", "score": 5}, "bob")
        self.assertEqual({(p["titles"][0]["type"], p["titles"][0]["title"]) for p in self.feed("ann")}, {("tv", "Breaking Bad")})
        activity = self.call("GET", "/api/user/activity", user="bob")[1]
        self.assertEqual({p["title"] for p in activity["ratings"] + activity["comments"]}, {"Breaking Bad"})

    def test_my_own_posts_are_in_my_feed_but_not_my_saves(self):
        db.add_to_watchlist({"tmdb_id": 1, "type": "movie", "title": "T"}, "ann")
        db.add_comment("ann", 7002, "hello", media_type="movie")
        self.assertEqual([p["kind"] for p in self.feed("ann")], ["commented"])

    def test_replies_are_counted_not_listed(self):
        db.add_comment("bob", 7002, "hello", media_type="movie")
        post = self.feed("ann")[0]
        self.call("POST", "/api/comments", {"tmdb_id": 7002, "media_type": "movie", "content": "hi", "parent_id": post["id"]}, "ann")
        self.assertEqual([(p["text"], p["replies"]) for p in self.feed("ann")], [("hello", 1)])

    def test_likes(self):
        db.add_rating("bob", 7003, 4, "good", media_type="movie")
        post = self.feed("ann")[0]
        like = {"kind": "rated", "id": post["id"], "on": True}
        for _ in range(2):
            self.assertEqual(self.call("POST", "/api/like", like, "ann")[0], 200)
        self.assertEqual([(p["likes"], p["liked"]) for p in self.feed("ann") + self.feed("bob")], [(1, True), (1, False)])
        db.add_rating("bob", 7003, 5, "better", media_type="movie")
        self.assertEqual(self.feed("ann")[0]["likes"], 1)
        self.call("POST", "/api/like", {**like, "on": False}, "ann")
        self.call("POST", "/api/like", like, "ann")
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(self.call("GET", "/api/notifications", user="bob")[1]["items"][0]["url"], "/?title=movie-7003")

    def test_liking_my_own_post_or_a_missing_one(self):
        db.add_comment("ann", 7002, "hello", media_type="movie")
        self.call("POST", "/api/like", {"kind": "commented", "id": self.feed("ann")[0]["id"], "on": True}, "ann")
        self.send.assert_not_called()
        self.assertEqual(self.call("POST", "/api/like", {"kind": "commented", "id": 999, "on": True}, "ann")[0], 404)
        for bad in ({"kind": "users", "id": 1}, {"kind": "commented", "id": "x"}, {"kind": [], "id": 1}):
            self.assertEqual(self.call("POST", "/api/like", {**bad, "on": True}, "ann")[0], 400)

    def test_a_titles_posts_come_from_everyone_and_only_that_title(self):
        db.add_comment("cat", 7001, "show", media_type="tv")
        db.add_comment("cat", 7001, "film with the same number", media_type="movie")
        posts = self.call("GET", "/api/posts?tmdb_id=7001&type=tv", user="ann")[1]
        self.assertEqual([p["text"] for p in posts], ["show"])


class AppFilesTest(ServerTestCase):
    def test_information_pages_have_short_addresses(self):
        for path, heading in (("/about", "About Vesper"), ("/terms", "Terms of use"), ("/privacy?x=1", "Privacy policy")):
            status, page = self.call("GET", path)
            self.assertEqual((status, self.headers.get_content_type()), (200, "text/html"), path)
            self.assertIn(f"<h1>{heading}</h1>", page)
        self.assertEqual(self.call("GET", "/nothing-here")[0], 404)

    def test_install_files_have_the_types_browsers_need(self):
        for path, kind in (("/manifest.webmanifest", "application/manifest+json"), ("/sw.js", "text/javascript"),
                           ("/images/icon-192.png", "image/png")):
            with self.subTest(path=path):
                req = urllib.request.Request(f"http://127.0.0.1:{self.httpd.server_address[1]}{path}", method="HEAD")
                with urllib.request.urlopen(req, timeout=5) as r:
                    self.assertEqual(r.headers.get_content_type(), kind)

    def test_pages_are_sent_small_and_only_once(self):
        whole = self.call("GET", "/app.js")[1]
        self.assertIsNone(self.headers["Content-Encoding"])
        self.assertEqual(self.headers["Cache-Control"], "no-cache")
        tag = self.headers["ETag"]
        with self.assertRaises(UnicodeDecodeError):
            self.call("GET", "/app.js", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(self.headers["Content-Encoding"], "gzip")
        self.assertLess(int(self.headers["Content-Length"]), len(whole) / 3)
        self.assertEqual(self.call("GET", "/app.js", headers={"If-None-Match": tag}), (304, ""))
        self.assertEqual(self.call("GET", "/app.js", headers={"If-None-Match": '"other"'})[0], 200)

    def test_files_outside_the_app_stay_out_of_reach(self):
        for path in ("/../python/server.py", "/%2e%2e/python/server.py", "/..%5cpython%5cserver.py"):
            self.assertNotIn("import json", self.call("GET", path)[1], path)

    def test_the_offline_copy_is_renewed_when_a_file_changes(self):
        first = self.call("GET", "/sw.js")[1]
        self.assertNotIn("__VERSION__", first)
        self.assertEqual(self.call("GET", "/sw.js")[1], first)
        self.patch(server, "app_version", return_value="changed")
        self.assertIn("vesper-changed", self.call("GET", "/sw.js")[1])

    def test_private_replies_are_small_but_never_kept(self):
        self.tmdb.return_value = {"results": [{"id": n, "title": "The same long name"} for n in range(200)]}
        with self.assertRaises(UnicodeDecodeError):
            self.call("GET", "/api/discover", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(self.headers["Content-Encoding"], "gzip")
        self.call("GET", "/api/watchlist", user="ann")
        self.assertIn("no-store", self.headers["Cache-Control"])


class TmdbTest(unittest.TestCase):
    def setUp(self):
        self.now = 0
        reply = mock.Mock(content=b'{"results": [{"id": 1}]}')
        self.get = mock.Mock(return_value=reply)
        for target, name, new in ((server.tmdb_session, "get", self.get), (server, "_tmdb_replies", {}),
                                  (server.time, "monotonic", lambda: self.now)):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)

    def test_the_same_question_is_asked_once_an_hour(self):
        server.tmdb_get("movie/1")["results"].append("changed by the caller")
        self.assertEqual(server.tmdb_get("movie/1"), {"results": [{"id": 1}]})
        server.tmdb_get("movie/1", page=2)
        self.assertEqual(self.get.call_count, 2)
        self.now = 3601
        server.tmdb_get("movie/1")
        self.assertEqual(self.get.call_count, 3)

    def test_failures_are_not_remembered(self):
        self.get.return_value.raise_for_status.side_effect = [OSError, None]
        with self.assertRaises(OSError):
            server.tmdb_get("movie/1")
        self.assertEqual(server.tmdb_get("movie/1"), {"results": [{"id": 1}]})

    def test_only_so_many_are_remembered(self):
        for n in range(server.TMDB_KEEP + 20):
            server.tmdb_get(f"movie/{n}")
        self.assertLessEqual(len(server._tmdb_replies), server.TMDB_KEEP)
