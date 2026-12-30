import json
import random
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from sqlch.core import curation, curation_db

START = int(datetime(2026, 6, 1).timestamp())
TITLE = lambda url: "Artist - Title"  # noqa: E731


def at(day, hour):
    return int((datetime(2026, 6, 1) + timedelta(days=day, hours=hour)).timestamp())


def probe(artist, when, title="Song"):
    return {"artist": artist, "title": title, "observed_at": when}


def shuffled(pool, days=14, per_day=200, seed=1):
    rnd = random.Random(seed)
    return [probe(f"a{rnd.randrange(pool)}", at(d, i * 24 / per_day), f"t{rnd.random()}")
            for d in range(days) for i in range(per_day)]


def with_shows(days=14, per_day=200, seed=1):
    """Six four-hour shows, each drawing on 300 artists of its own."""
    rnd = random.Random(seed)
    out = []
    for d in range(days):
        for i in range(per_day):
            hour = i * 24 / per_day
            out.append(probe(f"show{int(hour // 4)}-{rnd.randrange(300)}", at(d, hour),
                             f"t{rnd.random()}"))
    return out


class TestGate(unittest.TestCase):
    def test_shows_pass(self):
        self.assertIs(curation.gate(with_shows()), True)

    def test_a_shuffle_fails_whatever_the_pool(self):
        for pool in (300, 600, 1500):
            with self.subTest(pool=pool):
                self.assertIs(curation.gate(shuffled(pool)), False)

    def test_a_small_rotation_fails(self):
        self.assertIs(curation.gate(shuffled(40)), False)

    def test_too_few_days_is_undecided(self):
        self.assertIsNone(curation.gate(with_shows(days=3)))
        self.assertIsNone(curation.gate([]))

    def test_nothing_recurring_is_undecided(self):
        probes = [probe(f"{d}-{i}", at(d, i / 2)) for d in range(14) for i in range(40)]
        self.assertIsNone(curation.gate(probes))

    def test_being_off_at_night_is_not_a_rhythm(self):
        day_only = [p for p in shuffled(600, per_day=400)
                    if 9 <= datetime.fromtimestamp(p["observed_at"]).hour < 17]
        self.assertIs(curation.gate(day_only), False)

    def test_slots_wrap_around_midnight(self):
        self.assertTrue(curation._same_slot(at(0, 23.5), at(2, 0.5)))
        self.assertFalse(curation._same_slot(at(0, 12), at(1, 18)))


class TestDiscoveryYield(unittest.TestCase):
    def test_counts_distinct_tracks_and_ignores_case(self):
        probes = [probe("A", 1, "X"), probe("A", 2, "X"), probe("B", 3, "Y")]
        self.assertEqual(curation.discovery_yield(probes, {("a", "x")}), 0.5)

    def test_empty(self):
        self.assertEqual(curation.discovery_yield([], set()), 0.0)


class TestAdmission(unittest.TestCase):
    def test_good_station(self):
        self.assertIsNone(curation.admission_check("http://x", "rock", 128, prober=TITLE))

    def test_unknown_bitrate_is_let_through(self):
        for bitrate in (0, None):
            self.assertIsNone(curation.admission_check("http://x", ["rock"], bitrate, prober=TITLE))

    def test_refusals(self):
        self.assertIn("kbps", curation.admission_check("http://x", "rock", 32, prober=TITLE))
        self.assertIn("tags", curation.admission_check("http://x", "", 128, prober=TITLE))
        self.assertIn("titles", curation.admission_check("http://x", "rock", 128,
                                                         prober=lambda url: None))


class _DbCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict("os.environ", XDG_DATA_HOME=tmp.name, XDG_CACHE_HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        self.conn = curation_db.connect()
        self.addCleanup(self.conn.close)

    def fill(self, probes, sid="s1"):
        self.conn.executemany(
            "INSERT INTO candidate_probes VALUES (?, ?, ?, ?)",
            [(sid, p["artist"], p["title"], p["observed_at"]) for p in probes])
        self.conn.commit()

    def status(self, sid="s1"):
        return curation_db.get_state(self.conn, sid)["status"]


class TestEvaluate(_DbCase):
    def setUp(self):
        super().setUp()
        curation.start_probation(self.conn, "s1", now=START)
        self.end = START + curation.PROBATION_SECONDS

    def test_not_judged_early(self):
        self.fill(with_shows())
        self.assertIsNone(curation.evaluate(self.conn, "s1", now=self.end - 1))
        self.assertEqual(self.status(), "candidate")

    def test_good_station_becomes_a_preset(self):
        self.fill(with_shows())
        self.assertEqual(curation.evaluate(self.conn, "s1", now=self.end), "preset")
        self.assertEqual(curation_db.get_state(self.conn, "s1")["score"], 1.0)
        self.assertIsNone(curation.evaluate(self.conn, "s1", now=self.end + 1))

    def test_shuffle_is_rejected(self):
        self.fill(shuffled(600))
        self.assertEqual(curation.evaluate(self.conn, "s1", now=self.end), "rejected")

    def test_all_familiar_gets_one_more_probation_then_rejected(self):
        probes = with_shows()
        self.fill(probes)
        for p in probes:
            curation_db.record_heard_track(self.conn, "other", p["artist"], p["title"])
        self.assertEqual(curation.evaluate(self.conn, "s1", now=self.end), "candidate")
        again = curation_db.get_state(self.conn, "s1")["probation_ends_at"]
        self.assertEqual(again, self.end + curation.PROBATION_SECONDS)
        self.assertEqual(curation.evaluate(self.conn, "s1", now=again), "rejected")

    def test_listening_to_the_candidate_does_not_hurt_it(self):
        probes = with_shows()
        self.fill(probes)
        for p in probes:
            curation_db.record_heard_track(self.conn, "s1", p["artist"], p["title"])
        self.assertEqual(curation.evaluate(self.conn, "s1", now=self.end), "preset")

    def test_host_off_for_weeks_still_gives_a_full_second_probation(self):
        late = self.end + 60 * curation.DAY
        self.assertEqual(curation.evaluate(self.conn, "s1", now=late), "candidate")
        self.assertIsNone(curation.evaluate(self.conn, "s1", now=late + 1))
        self.assertEqual(
            curation.evaluate(self.conn, "s1", now=late + curation.PROBATION_SECONDS), "rejected")

    def test_starting_over_drops_old_samples(self):
        self.fill(with_shows())
        curation.start_probation(self.conn, "s1", now=START)
        self.assertEqual(curation_db.get_probes(self.conn, "s1"), [])


class TestTick(_DbCase):
    def test_polls_library_candidates_and_reports_verdicts(self):
        curation.start_probation(self.conn, "s1", now=START)
        curation.start_probation(self.conn, "gone", now=START)
        self.fill(with_shows())
        notices = []
        stations = [{"id": "s1", "name": "One", "url": "http://one"},
                    {"id": "plain", "name": "Plain", "url": "http://plain"}]
        asked = []
        with patch.object(curation.library, "list_stations", return_value=stations):
            curation.tick(self.conn, notices.append,
                          prober=lambda url: asked.append(url) or "New - Track")
        self.assertEqual(asked, ["http://one"])
        self.assertEqual(notices, ["One made your presets"])
        self.assertEqual(self.status("gone"), "candidate")

    def test_ads_and_bare_station_names_are_not_samples(self):
        st = [{"id": "s1", "url": "http://one"}]
        for title in (None, "Cool FM", 'Promo - text="Buy" song_spot="T"'):
            curation.poll_once(self.conn, st, prober=lambda url: title)
        self.assertEqual(curation_db.get_probes(self.conn, "s1"), [])


class TestHeard(_DbCase):
    def test_recorded_once_per_station(self):
        for _ in range(3):
            curation.record_heard("s1", "Hall &amp; Oates - Rich Girl")
        rows = self.conn.execute("SELECT artist, title FROM heard_tracks").fetchall()
        self.assertEqual([tuple(r) for r in rows], [("Hall & Oates", "Rich Girl")])

    def test_seeded_from_the_enrichment_cache_only_when_empty(self):
        cache = Path(curation.cache_dir()) / "enriched.json"
        cache.write_text(json.dumps({"bush::comedown": {"ts": 5}, "::untitled": {}}))
        curation.seed_heard(self.conn)
        self.assertEqual(curation_db.heard_pairs(self.conn), {("bush", "comedown")})
        cache.write_text(json.dumps({"new::one": {"ts": 5}}))
        curation.seed_heard(self.conn)
        self.assertEqual(len(curation_db.heard_pairs(self.conn)), 1)


class TestBadge(unittest.TestCase):
    def test_marks(self):
        soon = {"status": "candidate", "probation_ends_at": time.time() + 3600}
        self.assertEqual(curation.badge(soon), ("◌", "On probation, 1 day left"))
        self.assertEqual(curation.badge({"status": "preset"})[0], "◆")
        self.assertIsNone(curation.badge({"status": "rejected"}))
        self.assertIsNone(curation.badge(None))


class TestFrontends(_DbCase):
    def test_cli_add_starts_probation(self):
        from sqlch.cli import main as cli
        result = {"name": "Some FM", "url": "http://some.fm/s", "tags": "rock,indie", "bitrate": 128}
        with patch.object(cli.discover, "load_last_search", return_value=[result]), \
             patch.object(curation.admit, "__kwdefaults__", {"prober": TITLE}), \
             patch("builtins.print") as out:
            cli.add_cmd(["1"])
            cli.info_cmd(["some-fm"])
            cli.presets_cmd()
        self.assertEqual(self.status("some-fm"), "candidate")
        printed = " ".join(str(c.args[0]) for c in out.call_args_list if c.args)
        self.assertIn("On probation for 14 days", printed)
        self.assertIn('"tracks_sampled": 0', printed)
        self.assertIn("(14 days left)", printed)

    def test_daemon_curate_puts_it_on_probation_and_says_so(self):
        from sqlch.core import daemon
        st = {"id": "s1", "name": "One", "url": "http://one"}
        with patch.object(daemon.watcher, "push") as push, \
             patch.object(curation.admit, "__kwdefaults__", {"prober": TITLE}):
            daemon._admit(st, "rock", 128)
            daemon._admit(st, "", 128)
        self.assertEqual(self.status(), "candidate")
        self.assertEqual([c.args[0] for c in push.call_args_list],
                         ["One is on probation for 14 days", "One: no probation, it has no tags"])

    def test_daemon_curate_wants_a_library_station(self):
        from sqlch.core import daemon
        self.assertFalse(daemon._handle({"cmd": "curate", "id": "nope"})["ok"])


if __name__ == "__main__":
    unittest.main()
