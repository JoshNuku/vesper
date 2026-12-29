import json
import threading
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
    return {"uid": uid, "email": f"{uid}@example.test", "name": uid.title(), "picture": ""}


class ServerTestCase(DbTestCase):
    def setUp(self):
        super().setUp()
        for uid in ("ann", "bob", "cat"):
            self.add_user(uid)
        self.send = self.patch(server.ntfy, "send", return_value=True)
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


class SignInTest(ServerTestCase):
    def test_private_endpoints_need_a_token(self):
        calls = [("GET", p) for p in (
            "/api/watchlist?user_id=ann", "/api/user/profile?uid=ann", "/api/users/search", "/api/connections?user_id=ann",
            "/api/ratings?tmdb_id=1", "/api/comments?tmdb_id=1", "/api/reminders?user_id=ann",
            "/api/user/activity?user_id=ann", "/api/upcoming", "/api/for-you")]
        calls += [("POST", p) for p in (
            "/api/user/sync", "/api/user/settings", "/api/ntfy/test", "/api/watchlist", "/api/watchlist/remove",
            "/api/connections", "/api/ratings", "/api/comments", "/api/ratings/delete", "/api/comments/delete",
            "/api/reminders", "/api/reminders/update", "/api/reminders/delete")]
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
        status, me = self.call("POST", "/api/user/sync", {"uid": "ann", "email": "evil@x.test"}, user="new")
        self.assertEqual((status, me["uid"], me["email"]), (200, "new", "new@example.test"))
        self.assertEqual(db.get_user("ann")["email"], "ann@example.test")


class IsolationTest(ServerTestCase):
    def test_nobody_can_act_as_someone_else(self):
        as_ann = {"user_id": "ann", "uid": "ann", "requester_id": "ann"}
        hdr = {"X-User-Id": "ann"}
        self.call("POST", "/api/watchlist", {**as_ann, "item": {"tmdb_id": 5, "title": "X"}}, "bob", hdr)
        self.call("POST", "/api/ratings", {**as_ann, "tmdb_id": 5, "score": 1}, "bob")
        self.call("POST", "/api/comments", {**as_ann, "tmdb_id": 5, "content": "hi"}, "bob")
        self.call("POST", "/api/user/settings", {**as_ann, "ntfy_topic": "stolen"}, "bob")
        self.call("POST", "/api/reminders", {**as_ann, "tmdb_id": 5, "media_title": "X", "remind_at": "2030-01-01T00:00Z"}, "bob")
        self.call("POST", "/api/connections", {**as_ann, "receiver_id": "cat"}, "bob")
        self.assertEqual(db.load_watchlist("ann"), [])
        self.assertEqual(db.get_user_activity("ann"), {"ratings": [], "comments": []})
        self.assertNotEqual(db.get_user("ann")["ntfy_topic"], "stolen")
        self.assertEqual(db.get_user_reminders("ann"), [])
        self.assertFalse(db.are_connected("ann", "cat"))
        self.assertEqual(len(db.load_watchlist("bob")), 1)
        self.assertTrue(db.are_connected("bob", "cat"))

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

    def test_responses_never_hold_another_users_email_or_topic(self):
        db.manage_connection("ann", "bob", "request")
        db.add_rating("ann", 5, 4, "good")
        db.add_comment("ann", 5, "hello", target_user_id="bob")
        secret = db.get_user("ann")["ntfy_topic"]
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
        self.assertEqual(self.call("POST", "/api/user/settings", {"ntfy_topic": "a/b"}, "ann")[0], 400)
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

    def test_friend_push_goes_to_their_private_topic_once(self):
        for _ in range(2):
            self.call("POST", "/api/connections", {"receiver_id": "bob"}, "ann")
        topics = [c.args[0] for c in self.send.call_args_list]
        self.assertEqual(topics, [db.get_user("bob")["ntfy_topic"]])

    def test_strangers_cannot_push_to_private_people(self):
        db.update_user_settings("bob", is_public=False)
        self.call("POST", "/api/watchlist", {"item": {"tmdb_id": 5, "title": "X"}, "copied_from_uid": "bob"}, "ann")
        self.call("POST", "/api/comments", {"tmdb_id": 5, "content": "hi", "target_user_id": "bob"}, "ann")
        self.send.assert_not_called()

    def test_reminder_marked_sent_only_after_delivery(self):
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        db.add_custom_reminder("ann", 5, "X", "movie", "", past)
        self.send.return_value = False
        self.assertEqual(server.process_pending_reminders(), 0)
        self.assertEqual(len(db.get_user_reminders("ann")), 1)
        self.send.return_value = True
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

    def test_details_ask_for_watch_providers(self):
        self.call("GET", "/api/details?type=tv&id=1")
        self.assertIn("watch/providers", self.tmdb.call_args.kwargs["append_to_response"])

    def test_reminder_push_opens_the_title(self):
        db.add_custom_reminder("ann", 5, "X", "tv", "", "2020-01-01T00:00Z")
        with mock.patch.dict("os.environ", {"RENDER_EXTERNAL_URL": "https://v.test"}):
            server.process_pending_reminders()
        self.assertEqual(self.send.call_args.kwargs["click"], "https://v.test/?title=tv-5")
