import unittest
from datetime import date
from unittest import mock

from tests import helpers  # noqa: F401
import titles

TODAY = date(2030, 1, 1)


def movie(*releases):
    return {"release_dates": {"results": [
        {"iso_3166_1": "FR", "release_dates": [{"type": 3, "release_date": "2030-01-02T00:00:00.000Z"}]},
        {"iso_3166_1": "US", "release_dates": [{"type": t, "release_date": d + "T00:00:00.000Z"} for t, d in releases]}]}}


def show(day, season=1, episode=3):
    return {"next_episode_to_air": {"air_date": day, "season_number": season, "episode_number": episode}}


def item(tmdb_id, kind="movie"):
    return {"tmdb_id": tmdb_id, "type": kind, "title": f"T{tmdb_id}", "poster_path": "/p.jpg"}


class UpcomingTest(unittest.TestCase):
    def setUp(self):
        titles.clear_cache()

    def run_with(self, items, data, country=None):
        def get(path, **params):
            result = data[path]
            if isinstance(result, Exception):
                raise result
            return result
        self.get = mock.Mock(side_effect=get)
        return titles.upcoming(items, self.get, TODAY, country)

    def test_soonest_first_with_labels(self):
        out = self.run_with([item(1), item(2, "tv"), item(3)], {
            "movie/1": movie((3, "2030-01-20"), (4, "2030-01-10")), "tv/2": show("2030-01-05"),
            "movie/3": movie((5, "2030-01-03"))})
        self.assertEqual([(o["tmdb_id"], o["label"], o["date"]) for o in out],
                         [(2, "Season 1, episode 3", "2030-01-05"), (1, "Digital release (US)", "2030-01-10")])
        self.assertEqual((out[0]["title"], out[0]["type"], out[0]["poster_path"]), ("T2", "tv", "/p.jpg"))

    def test_films_use_the_chosen_country_even_when_cached(self):
        data = {"movie/1": movie((3, "2030-01-20"))}
        found = [self.run_with([item(1)], data, c)[0] for c in ("FR", "US", "GH")]
        self.assertEqual([(f["date"], f["label"]) for f in found],
                         [("2030-01-02", "In cinemas"), ("2030-01-20", "In cinemas"), ("2030-01-20", "In cinemas (US)")])

    def test_a_limited_release_counts_only_without_a_wide_one(self):
        pick = titles.movie_releases
        self.assertEqual(pick(movie((2, "2030-01-03"), (3, "2030-01-20"))["release_dates"]["results"], "US"),
                         [("cinema", "2030-01-20", "US")])
        self.assertEqual(pick(movie((2, "2030-01-03"))["release_dates"]["results"], "US"), [("cinema", "2030-01-03", "US")])

    def test_window_is_today_to_thirty_days(self):
        out = self.run_with([item(n, "tv") for n in range(1, 5)], {
            "tv/1": show("2029-12-31"), "tv/2": show("2030-01-01"), "tv/3": show("2030-01-31"), "tv/4": show("2030-02-01")})
        self.assertEqual([o["tmdb_id"] for o in out], [2, 3])

    def test_at_most_six(self):
        out = self.run_with([item(n, "tv") for n in range(1, 10)], {f"tv/{n}": show(f"2030-01-0{n}") for n in range(1, 10)})
        self.assertEqual([o["tmdb_id"] for o in out], [1, 2, 3, 4, 5, 6])

    def test_one_failure_or_odd_answer_does_not_hide_the_rest(self):
        out = self.run_with([item(1, "tv"), item(2, "tv"), item(3, "tv")], {
            "tv/1": RuntimeError("down"), "tv/2": show("2030-01-05"), "tv/3": {"next_episode_to_air": None}})
        self.assertEqual([o["tmdb_id"] for o in out], [2])

    def test_answers_are_cached_for_six_hours_but_failures_are_not(self):
        clock = mock.patch.object(titles.time, "monotonic", return_value=0).start()
        self.addCleanup(mock.patch.stopall)
        data = {"tv/1": show("2030-01-05"), "tv/2": RuntimeError("down")}
        self.run_with([item(1, "tv"), item(2, "tv")], data)
        self.run_with([item(1, "tv"), item(2, "tv")], data)
        self.assertEqual([c.args[0] for c in self.get.call_args_list], ["tv/2"])
        clock.return_value = 6 * 3600 + 1
        self.run_with([item(1, "tv")], data)
        self.assertEqual(self.get.call_count, 1)


class RecommendTest(unittest.TestCase):
    def setUp(self):
        titles.clear_cache()

    def test_ranks_by_agreement_skips_saved_and_explains(self):
        def rec(i, votes=5):
            return {"id": i, "title": f"R{i}", "vote_average": votes}
        data = {"movie/1/recommendations": {"results": [rec(10, 9), rec(11), rec(2)]},
                "movie/2/recommendations": {"results": [rec(11), rec(12, 7)]}}
        out = titles.recommend([item(1), item(2)], {}, lambda path: data[path])
        self.assertEqual([o["id"] for o in out], [11, 10, 12])
        self.assertEqual(out[0]["because"], ["T1", "T2"])
        self.assertEqual(out[1]["media_type"], "movie")

    def test_uses_five_seeds_favouring_high_scores(self):
        get = mock.Mock(return_value={"results": []})
        titles.recommend([item(n) for n in range(1, 13)], {9: 5, 1: 1, 12: 5}, get)
        self.assertEqual({c.args[0] for c in get.call_args_list},
                         {f"movie/{n}/recommendations" for n in (9, 2, 3, 4, 5)})

    def test_a_failed_seed_is_skipped(self):
        def get(path):
            if path.startswith("movie/1/"):
                raise RuntimeError("down")
            return {"results": [{"id": 5, "title": "R"}]}
        self.assertEqual([o["id"] for o in titles.recommend([item(1), item(2)], {}, get)], [5])

    def test_raises_when_every_seed_fails(self):
        with self.assertRaises(titles.Unavailable):
            titles.recommend([item(1)], {}, mock.Mock(side_effect=RuntimeError("down")))
