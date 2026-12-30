import contextlib
import io

from tests.helpers import DbTestCase, db
import remove_google_accounts as tool


class RemoveGoogleAccountsTest(DbTestCase):
    def setUp(self):
        super().setUp()
        for uid in ("old", "ann", "bob"):
            self.add_user(uid)
        db.ensure_bot("vesper", "Vesper", "")
        db._query("UPDATE users SET username_key = NULL, password_hash = NULL WHERE uid = ?;", ("old",))
        for uid in ("old", "ann"):
            db.add_to_watchlist({"tmdb_id": 603, "title": "The Matrix", "type": "movie"}, uid)
            db.add_comment(uid, 603, f"by {uid}", media_type="movie")
            db.add_rating(uid, 603, 4, media_type="movie")
            db.claim_alert(uid, "x")
            db.add_session(f"token-{uid}", uid, 9999999999, 0)
            db.add_custom_reminder(uid, 603, "The Matrix", remind_at="2027-01-01T10:00:00Z")
        self.posts = dict(db._query("SELECT user_id, id FROM comments;", fetch=True))
        db.add_comment("ann", 603, "reply to old", parent_id=self.posts["old"], media_type="movie")
        db.add_comment("bob", 603, "reply to ann", parent_id=self.posts["ann"], media_type="movie")
        for uid, post in (("ann", "old"), ("old", "ann"), ("bob", "ann")):
            db.set_like(uid, "commented", self.posts[post], True)
        db.manage_connection("ann", "old", "request")
        db.manage_connection("ann", "bob", "request")

    def run_tool(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            tool.main(list(args))
        return out.getvalue()

    def everything(self):
        tables = [*tool.OWNED, "users", "connections", "likes"]
        return {t: sorted(map(repr, db._query(f"SELECT * FROM {t};", fetch=True))) for t in tables}

    def test_without_delete_it_only_lists(self):
        before = self.everything()
        out = self.run_tool()
        self.assertIn("1 Google account", out)
        self.assertIn("old", out)
        self.assertNotIn("example.test", out)
        self.assertIn("Nothing was deleted", out)
        self.assertEqual(self.everything(), before)

    def test_delete_takes_the_google_account_and_everything_of_theirs(self):
        self.run_tool("--delete")
        self.assertEqual({r[0] for r in db._query("SELECT uid FROM users;", fetch=True)}, {"ann", "bob", "vesper"})
        for table in tool.OWNED:
            self.assertEqual(db._query(f"SELECT COUNT(*) FROM {table} WHERE user_id = ?;", ("old",), fetch=True), [(0,)], table)
        self.assertEqual([r[0] for r in db._query("SELECT content FROM comments ORDER BY id;", fetch=True)], ["by ann", "reply to ann"])
        self.assertEqual(db._query("SELECT user_id, post_id FROM likes;", fetch=True), [("bob", self.posts["ann"])])
        self.assertEqual(db._query("SELECT requester_id, receiver_id FROM connections;", fetch=True), [("ann", "bob")])
        self.assertEqual(db._query("SELECT user_id FROM watchlist;", fetch=True), [("ann",)])

    def test_nothing_to_do(self):
        self.run_tool("--delete")
        self.assertIn("No Google accounts", self.run_tool("--delete"))
