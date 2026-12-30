import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sqlch.core import playqueue, transport

A = {"source": "fake", "id": "a", "title": "A", "kind": "track"}
B = {"source": "fake", "id": "b", "title": "B", "kind": "track"}
C = {"source": "fake", "id": "c", "title": "C", "kind": "track"}
KEXP = {"id": "kexp", "name": "KEXP", "url": "http://kexp.example/s"}
WXPN = {"id": "wxpn", "name": "WXPN", "url": "http://wxpn.example/s"}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.patch(mock.patch.object(playqueue, "data_dir", lambda: Path(tmp.name)))
        self.player = self.patch(mock.patch.object(transport, "player"))
        self.player.current.return_value = None
        self.player.can_skip.return_value = False
        self.player.item_progress.return_value = (None, None)
        self.player.queued.return_value = None
        transport._refused = None
        self.library = self.patch(mock.patch.object(transport, "library"))
        self.notify = self.patch(mock.patch.object(transport, "notify"))
        self.src = mock.Mock()
        self.src.resolve.side_effect = lambda item: f"target:{item.get('id')}"
        self.patch(mock.patch.dict("sqlch.sources.REGISTRY", {"fake": self.src}))
        transport._dead = 0
        self.player.playback_failed.return_value = False

    def patch(self, p):
        m = p.start()
        self.addCleanup(p.stop)
        return m

    def item(self, it=A):
        return playqueue.make_entry("item", it)

    def station(self, st=KEXP):
        return playqueue.make_entry("station", st)

    def playing(self, entry, mode="media"):
        playqueue.set_mode(mode)
        playqueue.set_now(entry)

    def stations_start(self):
        """play_station succeeds: current becomes that very station object."""
        def started(st):
            self.player.current.return_value = {"type": "station", "item": st}
        self.player.play_station.side_effect = started

    def played_ids(self):
        return [c.args[1]["id"] for c in self.player.play_target.call_args_list]

    def state(self):
        return playqueue.read()


class TestStartItem(Base):
    def test_plays_sets_media_now_and_context(self):
        transport.start_item(B, context=[A, B, C])
        self.player.play_target.assert_called_once_with("target:b", B, start=None)
        s = self.state()
        self.assertEqual((s["mode"], s["now"]["item"]), ("media", B))
        self.assertEqual(s["context"]["index"], 1)

    def test_no_context_clears_the_old_one(self):
        transport.start_item(A, context=[A, B])
        transport.start_item(B)
        self.assertIsNone(self.state()["context"])

    def test_resume_uses_the_saved_point(self):
        with mock.patch.object(transport.progress, "get", return_value={"position": 300}), \
             mock.patch.object(transport.progress, "resume_point", return_value=300.0):
            transport.start_item(A, resume=True)
        self.player.play_target.assert_called_once_with("target:a", A, start=300.0)

    def test_unknown_source_and_resolve_errors(self):
        with self.assertRaisesRegex(transport.PlayError, "unknown source: nope"):
            transport.start_item({"source": "nope", "id": "x"})
        self.src.resolve.side_effect = FileNotFoundError("gone")
        with self.assertRaisesRegex(transport.PlayError, "resolve failed: gone"):
            transport.start_item(A)
        self.player.play_target.assert_not_called()

    def test_play_mode_reaches_resolve(self):
        self.src.PLAY_MODES = (("Album", "album"), ("Track", "track"))
        self.src.resolve.side_effect = lambda item, mode=None: f"target:{item['id']}:{mode}"
        transport.start_item(A, mode="album")
        self.player.play_target.assert_called_once_with("target:a:album", A, start=None)

    def test_unknown_play_mode_is_refused(self):
        self.src.PLAY_MODES = (("Album", "album"),)
        with self.assertRaisesRegex(transport.PlayError, "unknown play mode: bogus"):
            transport.start_item(A, mode="bogus")
        self.player.play_target.assert_not_called()

    def test_item_without_id_still_plays_but_is_not_recorded(self):
        transport.start_item({"source": "fake", "title": "t"})
        self.player.play_target.assert_called_once()
        self.assertIsNone(self.state()["now"])


class TestStartStation(Base):
    def test_sets_radio_and_now(self):
        self.stations_start()
        transport.start_station(KEXP)
        self.player.play_station.assert_called_once_with(KEXP)
        s = self.state()
        self.assertEqual((s["mode"], s["now"]["station"]["id"]), ("radio", "kexp"))

    def test_parks_the_playing_item_first(self):
        self.player.current.return_value = {"type": "item", "item": A}
        self.player.item_progress.return_value = (120.0, 300.0)
        transport.start_station(KEXP)
        r = self.state()["resume"]
        self.assertEqual((r["entry"]["item"]["id"], r["pos"], r["dur"]), ("a", 120.0, 300.0))

    def test_station_that_would_not_start_changes_nothing(self):
        self.player.current.return_value = None
        transport.start_station(KEXP)
        self.assertEqual(self.state()["mode"], "radio")
        self.assertIsNone(self.state()["now"])


    def test_refused_station_while_media_plays_changes_nothing(self):
        a = self.item(A)
        self.playing(a)
        self.player.current.return_value = {"type": "item", "item": A}  # refusal leaves it
        transport.start_station(KEXP)
        s = self.state()
        self.assertEqual((s["mode"], s["now"]["uid"]), ("media", a["uid"]))


class TestPark(Base):
    def test_ignores_radio_idle_and_unloaded(self):
        for cur in (None, {"type": "station", "item": KEXP}):
            self.player.current.return_value = cur
            transport.park()
        self.player.current.return_value = {"type": "item", "item": A}
        self.player.item_progress.return_value = (0, None)
        transport.park()
        self.assertIsNone(self.state()["resume"])


class TestAdvance(Base):
    def test_plays_the_head_and_files_the_finished_one(self):
        a, b = self.item(A), self.item(B)
        self.playing(a)
        playqueue.add(b)
        self.assertTrue(transport.advance())
        self.assertEqual(self.played_ids(), ["b"])
        s = self.state()
        self.assertEqual((s["entries"], s["now"]["uid"], s["mode"]), ([], b["uid"], "media"))
        self.assertEqual([h["uid"] for h in s["history"]], [a["uid"]])

    def test_falls_back_to_the_context(self):
        playqueue.set_context([A, B, C], "a")
        self.playing(self.item(A))
        self.assertTrue(transport.advance())
        self.assertEqual(self.played_ids(), ["b"])
        self.assertTrue(transport.advance())
        self.assertEqual(self.played_ids(), ["b", "c"])
        self.assertFalse(transport.advance())

    def test_explicit_queue_beats_the_context(self):
        playqueue.set_context([A, B], "a")
        self.playing(self.item(A))
        playqueue.add(self.item(C))
        transport.advance()
        self.assertEqual(self.played_ids(), ["c"])

    def test_nothing_left(self):
        self.playing(self.item(A))
        self.assertFalse(transport.advance())
        self.player.play_target.assert_not_called()

    def test_station_entry_flips_to_radio_and_keeps_the_rest(self):
        self.playing(self.item(A))
        st, b = self.station(), self.item(B)
        playqueue.add(st)
        playqueue.add(b)
        self.stations_start()
        self.assertTrue(transport.advance())
        self.player.play_station.assert_called_once_with(st["station"])
        s = self.state()
        self.assertEqual((s["mode"], s["now"]["uid"]), ("radio", st["uid"]))
        self.assertEqual([e["uid"] for e in s["entries"]], [b["uid"]])
        self.assertEqual((s["resume"]["entry"]["uid"], s["resume"]["pos"]), (b["uid"], 0.0))

    def test_station_entry_with_nothing_after_clears_resume(self):
        playqueue.set_resume(self.item(A), 50.0, 100.0)
        playqueue.add(self.station())
        self.stations_start()
        transport.advance()
        self.assertIsNone(self.state()["resume"])

    def test_refused_station_entry_is_a_failure(self):
        a = self.item(A)
        self.playing(a)
        self.player.current.return_value = {"type": "item", "item": A}
        playqueue.add(self.station())
        self.assertFalse(transport.advance())
        s = self.state()
        self.assertEqual((s["mode"], s["now"]["uid"], s["history"]), ("media", a["uid"], []))
        self.notify.notify.assert_called()

    def test_unplayable_entries_are_skipped_with_a_notice(self):
        self.playing(self.item(A))
        bad = self.item({"source": "fake", "id": "bad"})
        good = self.item(C)
        self.src.resolve.side_effect = (
            lambda item: (_ for _ in ()).throw(OSError("nope")) if item["id"] == "bad"
            else f"target:{item['id']}")
        playqueue.add(bad)
        playqueue.add(good)
        self.assertTrue(transport.advance())
        self.assertEqual(self.played_ids(), ["c"])
        self.notify.notify.assert_called_once()

    def test_three_failures_in_a_row_stop_advance(self):
        self.playing(self.item(A))
        self.src.resolve.side_effect = OSError("nope")
        for i in range(4):
            playqueue.add(self.item({"source": "fake", "id": f"x{i}"}))
        self.assertFalse(transport.advance())
        self.assertEqual(len(self.state()["entries"]), 1)  # the fourth was never tried
        self.src.resolve.side_effect = lambda item: f"target:{item['id']}"
        self.assertTrue(transport.advance())  # a fresh press tries the rest
        self.assertEqual(self.played_ids(), ["x3"])

    def test_failures_outside_advance_do_not_block_it(self):
        self.src.resolve.side_effect = OSError("nope")
        for _ in range(3):
            self.assertFalse(transport.play_entry(self.item(C)))
        self.src.resolve.side_effect = lambda item: f"target:{item['id']}"
        playqueue.add(self.item(B))
        self.assertTrue(transport.advance())
        self.assertEqual(self.played_ids(), ["b"])


class TestNextPrev(Base):
    def test_radio_next_and_prev_cycle_stations(self):
        self.player.current.return_value = {"type": "station", "item": KEXP}
        self.library.next_station.return_value = WXPN
        transport.next_cmd()
        self.library.next_station.assert_called_once_with("kexp")
        self.player.play_station.assert_called_with(WXPN)
        self.library.prev_station.return_value = KEXP
        transport.prev_cmd()
        self.library.prev_station.assert_called_once_with("kexp")

    def test_radio_next_when_idle_starts_the_first_station(self):
        self.library.list_stations.return_value = [KEXP, WXPN]
        transport.next_cmd()
        self.player.play_station.assert_called_once_with(KEXP)
        self.player.play_station.reset_mock()
        transport.prev_cmd()
        self.player.play_station.assert_called_once_with(WXPN)

    def test_media_next_advances(self):
        self.playing(self.item(A))
        playqueue.add(self.item(B))
        transport.next_cmd()
        self.assertEqual(self.played_ids(), ["b"])

    def test_media_prev_restarts_when_more_than_three_seconds_in(self):
        self.playing(self.item(A))
        playqueue.push_history(self.item(B))
        self.player.current.return_value = {"type": "item", "item": A}
        self.player.item_progress.return_value = (3.5, 100.0)
        transport.prev_cmd()
        self.player.seek.assert_called_once_with(0.0)
        self.player.play_target.assert_not_called()

    def test_media_prev_steps_back_and_requeues_the_current(self):
        a, b = self.item(A), self.item(B)
        self.playing(a)
        playqueue.push_history(b)
        self.player.current.return_value = {"type": "item", "item": A}
        self.player.item_progress.return_value = (2.0, 100.0)
        transport.prev_cmd()
        self.assertEqual(self.played_ids(), ["b"])
        s = self.state()
        self.assertEqual(s["now"]["uid"], b["uid"])
        self.assertEqual([e["uid"] for e in s["entries"]], [a["uid"]])
        self.assertEqual(s["history"], [])

    def test_media_prev_failure_restores_history_and_keeps_now(self):
        a, b = self.item(A), self.item(B)
        self.playing(a)
        playqueue.push_history(b)
        self.player.current.return_value = {"type": "item", "item": A}
        self.player.item_progress.return_value = (2.0, 100.0)
        self.src.resolve.side_effect = OSError("gone")
        transport.prev_cmd()
        s = self.state()
        self.assertEqual([h["uid"] for h in s["history"]], [b["uid"]])
        self.assertEqual(s["entries"], [])
        self.assertEqual(s["now"]["uid"], a["uid"])

    def test_media_prev_into_a_station_parks_the_requeued_item(self):
        a, b, st = self.item(A), self.item(B), self.station()
        self.playing(a)
        playqueue.add(b)
        playqueue.push_history(st)
        self.player.current.return_value = {"type": "item", "item": A}
        self.player.item_progress.return_value = (2.0, 100.0)
        self.stations_start()
        transport.prev_cmd()
        s = self.state()
        self.assertEqual(s["mode"], "radio")
        self.assertEqual([e["uid"] for e in s["entries"]], [a["uid"], b["uid"]])
        self.assertEqual((s["resume"]["entry"]["uid"], s["resume"]["pos"]), (a["uid"], 0.0))

    def test_media_prev_with_no_history_restarts(self):
        self.playing(self.item(A))
        self.player.current.return_value = {"type": "item", "item": A}
        self.player.item_progress.return_value = (1.0, 100.0)
        transport.prev_cmd()
        self.player.seek.assert_called_once_with(0.0)

    def test_media_prev_on_a_station_never_seeks(self):
        self.playing(self.station())
        self.player.current.return_value = {"type": "station", "item": KEXP}
        self.player.item_progress.return_value = (500.0, None)
        transport.prev_cmd()
        self.player.seek.assert_not_called()

    def test_media_prev_on_a_station_steps_back_through_history(self):
        self.playing(self.station())
        playqueue.push_history(self.item(B))
        self.player.current.return_value = {"type": "station", "item": KEXP}
        self.player.item_progress.return_value = (500.0, None)
        transport.prev_cmd()
        self.player.seek.assert_not_called()
        self.assertEqual(self.played_ids(), ["b"])

    def test_media_prev_when_idle_does_nothing(self):
        self.playing(None)
        transport.prev_cmd()
        self.player.seek.assert_not_called()


class TestSetMode(Base):
    def test_to_media_resumes_at_the_saved_point(self):
        a = self.item(A)
        playqueue.set_resume(a, 100.0, 300.0)
        playqueue.add(a)  # as after a station entry: the head is also the resume entry
        transport.set_mode("media")
        self.player.play_target.assert_called_once_with("target:a", A, start=100.0)
        s = self.state()
        self.assertEqual((s["mode"], s["entries"], s["resume"]), ("media", [], None))

    def test_resume_near_the_end_starts_over(self):
        playqueue.set_resume(self.item(A), 295.0, 300.0)
        transport.set_mode("media")
        self.player.play_target.assert_called_once_with("target:a", A, start=None)

    def test_resume_before_the_minimum_starts_over(self):
        playqueue.set_resume(self.item(A), 5.0, 300.0)
        transport.set_mode("media")
        self.player.play_target.assert_called_once_with("target:a", A, start=None)

    def test_to_media_without_resume_plays_the_head(self):
        playqueue.add(self.item(B))
        transport.set_mode("media")
        self.assertEqual(self.played_ids(), ["b"])

    def test_to_media_with_nothing_only_flips_the_mode(self):
        transport.set_mode("media")
        self.player.play_target.assert_not_called()
        self.assertEqual(self.state()["mode"], "media")

    def test_to_radio_parks_then_starts_the_last_station(self):
        self.playing(self.item(A))
        self.player.current.return_value = {"type": "item", "item": A}
        self.player.item_progress.return_value = (60.0, 200.0)
        self.library.last_played_station.return_value = KEXP
        self.stations_start()
        transport.set_mode("radio")
        self.player.play_station.assert_called_once_with(KEXP)
        s = self.state()
        self.assertEqual((s["mode"], s["resume"]["pos"]), ("radio", 60.0))

    def test_to_radio_without_a_last_station_only_flips(self):
        self.playing(self.item(A))
        self.library.last_played_station.return_value = None
        transport.set_mode("radio")
        self.player.play_station.assert_not_called()
        self.assertEqual(self.state()["mode"], "radio")

    def test_radio_to_radio_is_a_no_op(self):
        transport.set_mode("radio")
        self.player.play_station.assert_not_called()

    def test_media_to_media_while_playing_is_a_no_op(self):
        self.playing(self.item(A))
        self.player.current.return_value = {"type": "item", "item": A}
        playqueue.add(self.item(B))
        transport.set_mode("media")
        self.player.play_target.assert_not_called()

    def test_idle_media_resumes_the_parked_item(self):
        self.playing(None)
        playqueue.set_resume(self.item(A), 100.0, 300.0)
        transport.set_mode("media")
        self.player.play_target.assert_called_once_with("target:a", A, start=100.0)
        self.assertIsNone(self.state()["resume"])

    def test_unknown_mode_raises(self):
        with self.assertRaises(ValueError):
            transport.set_mode("shuffle")


class TestParkedHead(Base):
    """A station started from the queue parks the head; later edits to the
    queue must not leave media resuming a stale one."""

    def setUp(self):
        super().setUp()
        self.stations_start()
        self.h, self.j = self.item(A), self.item(B)
        playqueue.add(self.station())
        playqueue.add(self.h)
        playqueue.add(self.j)
        self.assertTrue(transport.advance())  # the station; parks H

    def test_a_move_to_the_front_plays_the_new_head(self):
        playqueue.move(self.j["uid"], 0)
        transport.set_mode("media")
        self.assertEqual(self.played_ids(), ["b"])

    def test_a_removed_head_plays_the_next(self):
        playqueue.remove(self.h["uid"])
        transport.set_mode("media")
        self.assertEqual(self.played_ids(), ["b"])

    def test_a_cleared_queue_starts_nothing(self):
        playqueue.clear()
        transport.set_mode("media")
        self.player.play_target.assert_not_called()
        s = self.state()
        self.assertEqual((s["mode"], s["resume"]), ("media", None))


class TestPlayEntry(Base):
    def test_item_entry_plays_and_drops_the_context(self):
        playqueue.set_context([A, B], "a")
        self.assertTrue(transport.play_entry(self.item(C)))
        self.assertEqual(self.played_ids(), ["c"])
        self.assertIsNone(self.state()["context"])

    def test_failed_entry_returns_false(self):
        self.src.resolve.side_effect = OSError("nope")
        self.assertFalse(transport.play_entry(self.item(C)))


class TestTick(Base):
    def setUp(self):
        super().setUp()
        self.player.current.return_value = {"type": "item", "item": A}

    def test_not_ended_does_nothing(self):
        self.player.playback_ended.return_value = False
        playqueue.add(self.item(B))
        transport.tick()
        self.player.play_target.assert_not_called()

    def test_radio_and_idle_do_nothing(self):
        self.player.playback_ended.return_value = True
        for cur in (None, {"type": "station", "item": KEXP}):
            self.player.current.return_value = cur
            transport.tick()
        self.player.play_target.assert_not_called()
        self.player.stop.assert_not_called()

    def test_ended_advances(self):
        self.player.playback_ended.return_value = True
        playqueue.add(self.item(B))
        transport.tick()
        self.assertEqual(self.played_ids(), ["b"])

    def test_ended_with_nothing_left_stops_and_clears(self):
        self.player.playback_ended.return_value = True
        self.playing(self.item(A))
        playqueue.set_resume(self.item(A), 299.0, 300.0)
        transport.tick()
        self.player.stop.assert_called_once_with(notify_user=False)
        s = self.state()
        self.assertEqual((s["now"], s["resume"]), (None, None))

    def test_ended_handoff_is_left_to_autoplay(self):
        self.player.current.return_value = {"type": "item", "item": A, "handoff": "spotify"}
        self.player.playback_ended.return_value = True
        transport.tick()
        self.player.stop.assert_not_called()


class TestPreload(Base):
    """Near the end of an item the tick hands mpv the next one, and the queue
    catches up once mpv has gone on to it."""

    def setUp(self):
        super().setUp()
        self.player.current.return_value = {"type": "item", "item": A}
        self.player.playback_ended.return_value = False
        self.player.item_progress.return_value = (190.0, 200.0)
        self.player.enqueue.side_effect = self.enqueue
        self.player.dequeue.side_effect = lambda: self.hold(None)
        self.player.follow_queued.side_effect = lambda: False
        self.a, self.b, self.c = self.item(A), self.item(B), self.item(C)
        self.playing(self.a)

    def hold(self, tag):
        self.player.queued.return_value = tag

    def enqueue(self, target, item, tag):
        self.hold(tag)
        return True

    def mpv_moves_on(self):
        def follow():
            self.hold(None)
            return True
        self.player.follow_queued.side_effect = follow

    def enqueued(self):
        return [c.args[0] for c in self.player.enqueue.call_args_list]

    def test_hands_over_the_head_once_without_touching_the_queue(self):
        playqueue.add(self.b)
        transport.tick()
        transport.tick()
        self.assertEqual(self.enqueued(), ["target:b"])
        s = self.state()
        self.assertEqual((s["now"], s["entries"]), (self.a, [self.b]))

    def test_not_before_the_last_seconds_or_without_a_duration(self):
        playqueue.add(self.b)
        for progress in ((100.0, 200.0), (190.0, None), (None, None)):
            self.player.item_progress.return_value = progress
            transport.tick()
        self.assertEqual(self.enqueued(), [])

    def test_a_station_or_an_empty_queue_is_not_preloaded(self):
        transport.tick()
        playqueue.add(self.station())
        transport.tick()
        self.assertEqual(self.enqueued(), [])

    def test_an_edited_queue_replaces_the_preload(self):
        playqueue.add(self.b)
        transport.tick()
        playqueue.add(self.c, play_next=True)
        transport.tick()
        self.player.dequeue.assert_called_once_with()
        self.assertEqual(self.enqueued(), ["target:b", "target:c"])

    def test_a_refused_or_unresolvable_item_is_tried_once_and_silently(self):
        playqueue.add(self.b)
        self.player.enqueue.side_effect = lambda *a: False
        transport.tick()
        transport.tick()
        self.assertEqual(len(self.enqueued()), 1)
        playqueue.add(self.c, play_next=True)
        self.src.resolve.side_effect = OSError("gone")
        self.src.resolve.reset_mock()
        transport.tick()
        transport.tick()
        self.assertEqual(self.src.resolve.call_count, 1)
        self.notify.notify.assert_not_called()

    def test_queue_catches_up_when_mpv_moves_on(self):
        playqueue.add(self.b)
        playqueue.add(self.c)
        transport.tick()
        self.mpv_moves_on()
        self.player.item_progress.return_value = (0.2, 200.0)
        transport.tick()
        s = self.state()
        self.assertEqual((s["now"], s["entries"], s["history"]), (self.b, [self.c], [self.a]))
        self.player.play_target.assert_not_called()

    def test_context_catches_up_too(self):
        playqueue.set_context([A, B, C], "a")
        transport.tick()
        self.assertEqual(self.enqueued(), ["target:b"])
        self.assertEqual(self.state()["context"]["index"], 0)
        self.mpv_moves_on()
        transport.park()  # any call catches up, not only the tick
        s = self.state()
        self.assertEqual((s["context"]["index"], s["now"]["item"]), (1, B))

    def test_next_right_after_the_switch_skips_to_the_one_after(self):
        playqueue.add(self.b)
        playqueue.add(self.c)
        transport.tick()
        self.mpv_moves_on()
        transport.next_cmd()
        self.assertEqual(self.played_ids(), ["c"])

    def test_a_preload_that_will_not_load_is_not_blamed_on_the_finished_item(self):
        playqueue.add(self.b)
        transport.tick()
        self.player.playback_failed.return_value = True
        transport.tick()
        self.notify.notify.assert_not_called()
        self.assertEqual(self.played_ids(), ["b"])


class TestTickFailures(Base):
    def setUp(self):
        super().setUp()
        self.player.current.return_value = {"type": "item", "item": A}
        self.player.playback_ended.return_value = False
        self.player.playback_failed.return_value = True
        for i in range(4):
            playqueue.add(self.item({"source": "fake", "id": f"q{i}", "title": f"Q{i}"}))

    def test_two_dead_items_advance_and_the_third_stops(self):
        self.playing(self.item(A))
        transport.tick()
        transport.tick()
        self.assertEqual(self.played_ids(), ["q0", "q1"])
        self.player.stop.assert_not_called()
        transport.tick()
        self.player.stop.assert_called_once_with(notify_user=False)
        self.assertEqual(self.played_ids(), ["q0", "q1"])
        s = self.state()
        self.assertEqual((s["now"], s["resume"]), (None, None))
        self.assertEqual(transport._dead, 0)
        self.notify.notify.assert_any_call("sqlch", "Queue stopped: too many entries failed to play")

    def test_each_failure_is_announced(self):
        transport.tick()
        self.notify.notify.assert_called_once_with("sqlch error", "Couldn't play A")

    def test_a_natural_end_resets_the_count(self):
        transport.tick()
        transport.tick()
        self.player.playback_failed.return_value = False
        self.player.playback_ended.return_value = True
        transport.tick()
        self.assertEqual(transport._dead, 0)
        self.player.playback_failed.return_value = True
        self.player.playback_ended.return_value = False
        transport.tick()
        self.player.stop.assert_not_called()

    def test_a_user_action_resets_the_count(self):
        transport.tick()
        transport._dead = 2
        transport.start_item(B)
        self.assertEqual(transport._dead, 0)


class TestStop(Base):
    def test_parks_stops_and_clears_now(self):
        self.playing(self.item(A))
        self.player.current.return_value = {"type": "item", "item": A}
        self.player.item_progress.return_value = (80.0, 200.0)
        transport.stop()
        self.player.stop.assert_called_once_with()
        s = self.state()
        self.assertEqual((s["now"], s["resume"]["pos"]), (None, 80.0))


class TestExternalQueue(Base):
    """An item handed off to an external player (Spotify) has its own queue,
    so next and prev skip there instead of walking ours."""

    def setUp(self):
        super().setUp()
        self.player.can_skip.return_value = True
        playqueue.add(self.item(B))

    def test_next_skips_in_the_external_player(self):
        transport.next_cmd()
        self.player.skip.assert_called_once_with(True)
        self.assertEqual(len(self.state()["entries"]), 1)

    def test_prev_skips_in_the_external_player(self):
        transport.prev_cmd()
        self.player.skip.assert_called_once_with(False)

    def test_mpris_can_always_go_both_ways(self):
        playqueue.clear()
        self.assertTrue(transport.can_go_next())
        self.assertTrue(transport.can_go_previous())


class TestCanGo(Base):
    def test_radio_needs_stations(self):
        self.library.list_stations.return_value = []
        self.assertFalse(transport.can_go_next())
        self.assertFalse(transport.can_go_previous())
        self.library.list_stations.return_value = [KEXP]
        self.assertTrue(transport.can_go_next())
        self.assertTrue(transport.can_go_previous())

    def test_media_next_needs_entries_or_context(self):
        playqueue.set_mode("media")
        self.assertFalse(transport.can_go_next())
        playqueue.add(self.item(B))
        self.assertTrue(transport.can_go_next())
        playqueue.clear()
        playqueue.set_context([A, B], "a")
        self.assertTrue(transport.can_go_next())

    def test_media_previous_needs_history_or_something_playing(self):
        playqueue.set_mode("media")
        self.assertFalse(transport.can_go_previous())
        playqueue.push_history(self.item(B))
        self.assertTrue(transport.can_go_previous())


if __name__ == "__main__":
    unittest.main()
