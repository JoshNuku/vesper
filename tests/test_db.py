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

    def test_new_topic_is_random_and_survives_sign_in(self):
        uid = "abcdefgh12345"
        first = self.add_user(uid)["ntfy_topic"]
        self.assertRegex(first, r"^vesper-[A-Za-z0-9_-]{20,}$")
        self.assertNotIn(uid[:8], first)
        self.assertNotEqual(first, db.new_topic())
        db.upsert_user(uid, "a@b.c", "Ann", "")
        self.assertEqual(db.get_user(uid)["ntfy_topic"], first)

    def test_existing_guessable_topic_keeps_working(self):
        self.add_user("abcdefgh1")
        db.update_user_settings("abcdefgh1", ntfy_topic="vesper-abcdefgh")
        db.upsert_user("abcdefgh1", "a@b.c", "Ann", "")
        self.assertEqual(db.get_user("abcdefgh1")["ntfy_topic"], "vesper-abcdefgh")
