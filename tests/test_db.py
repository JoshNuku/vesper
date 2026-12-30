from tests.helpers import DbTestCase, db


class VisibilityTest(DbTestCase):
    def test_private_list_is_for_owner_and_friends(self):
        self.add_user("owner")
        self.add_user("friend")
        self.add_user("stranger")
        self.assertTrue(db.manage_connection("friend", "owner", "request"))
        db.update_user_settings("owner", is_public=False)
        self.assertTrue(db.can_view_watchlist("owner", "owner"))
        self.assertTrue(db.can_view_watchlist("friend", "owner"))
        self.assertFalse(db.can_view_watchlist("stranger", "owner"))

    def test_public_list_is_visible_and_unknown_owner_is_not(self):
        self.add_user("owner")
        self.add_user("stranger")
        self.assertTrue(db.can_view_watchlist("stranger", "owner"))
        self.assertFalse(db.can_view_watchlist("stranger", "nobody"))

    def test_private_or_unknown_people_and_self_cannot_be_added(self):
        self.add_user("private", public=False)
        self.add_user("stranger")
        for target in ("private", "nobody", "stranger"):
            self.assertFalse(db.manage_connection("stranger", target, "request"))
            self.assertFalse(db.are_connected("stranger", target))

    def test_friendship_works_both_ways_and_can_be_removed(self):
        self.add_user("a")
        self.add_user("b")
        db.manage_connection("a", "b", "request")
        self.assertTrue(db.are_connected("b", "a"))
        db.manage_connection("b", "a", "request")
        self.assertEqual(len(db.get_user_connections("a")), 1)
        db.manage_connection("b", "a", "remove")
        self.assertFalse(db.are_connected("a", "b"))


class PrivacyTest(DbTestCase):
    def test_search_shows_only_public_fields_and_ignores_email(self):
        self.add_user("u1", "Ann")
        self.assertEqual(db.get_public_users(query="ann"),
                         [{"uid": "u1", "display_name": "Ann", "photo_url": ""}])
        self.assertEqual(db.get_public_users(query="example.test"), [])

    def test_an_older_database_with_an_unused_column_still_works(self):
        db._query("ALTER TABLE users ADD COLUMN ntfy_topic TEXT;", ())
        db.init_db()
        user = self.add_user("old", "Ann", public=False)
        self.assertEqual((user["display_name"], user["is_public"]), ("Ann", False))
        self.assertNotIn("ntfy_topic", user)

    def test_a_database_from_before_countries_is_upgraded(self):
        self.add_user("old", "Ann")
        db._query("ALTER TABLE users DROP COLUMN country;", ())
        db.init_db()
        self.assertIsNone(db.get_user("old")["country"])
        self.assertEqual(db.update_user_settings("old", country="GH")["country"], "GH")


class ActivityTest(DbTestCase):
    def test_my_activity_names_the_titles_from_saved_lists(self):
        self.add_user("ann")
        db.add_to_watchlist({"tmdb_id": 603, "title": "The Matrix", "type": "movie", "poster_path": "/m.jpg"}, "ann")
        db.add_comment("ann", 603, "Again!", media_type="movie")
        comment = db.get_user_activity("ann")["comments"][0]
        self.assertEqual((comment.get("title"), comment.get("poster_path")), ("The Matrix", "/m.jpg"))
