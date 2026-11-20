import time
import unittest

from _helpers import DEMO_SONG, Rig

from sd80ctl.controller import Sd80Error
from sd80ctl.song import SongSpec, compile_song


class ControllerTest(unittest.TestCase):
    def setUp(self):
        self.rig = Rig()
        self.ctl, self.port = self.rig.ctl, self.rig.port

    def tearDown(self):
        self.rig.close()

    def test_init_puts_the_module_in_a_known_state(self):
        result = self.ctl.init("native")
        msgs = self.port.messages
        native_on = [0xF0, 0x41, 0x10, 0x00, 0x48, 0x12, 0, 0, 0, 0, 0, 0, 0xF7]
        self.assertIn(native_on, msgs)
        after = msgs[msgs.index(native_on) + 1:]
        self.assertIn([0xB0, 0, 96], after)             # Piano 1 on channel 1
        self.assertIn([0xB9, 0, 104], after)            # Standard Set on channel 10
        self.assertEqual(result["mode"], "native")
        self.assertTrue(result["connected"])
        self.assertEqual(self.ctl.channel_state("A", 10)["instrument_id"], "dcla-001-00")
        self.assertEqual(self.ctl.snapshot()["channels"], {})    # nothing "in use" yet

    def test_set_channel_sends_bank_then_program(self):
        out = self.ctl.set_channel("A", 4, "sol-067-00", volume=90, pan=40)
        self.assertEqual(self.port.messages,
                         [[0xB3, 0, 98], [0xB3, 32, 0], [0xC3, 66], [0xB3, 7, 90], [0xB3, 10, 40]])
        self.assertEqual(out["tone"]["id"], "sol-067-00")
        self.assertNotIn("hints", out)
        st = self.ctl.channel_state("A", 4)
        self.assertEqual((st["volume"], st["pan"], st["name"]), (90, 40, "Blow Tenor"))

    def test_mfx_hint(self):
        out = self.ctl.set_channel("A", 5, "enh-031-00")
        self.assertIn("A1-A3", out["hints"][0])
        self.assertIn("con-031-00", out["hints"][0])
        self.assertNotIn("hints", self.ctl.set_channel("A", 2, "enh-031-00"))

    def test_bad_arguments(self):
        for call in (lambda: self.ctl.set_channel("A", 17, "sol-001-00"),
                     lambda: self.ctl.set_channel("C", 1, "sol-001-00"),
                     lambda: self.ctl.set_channel("A", 1),
                     lambda: self.ctl.set_channel("A", 1, "nope-1-0"),
                     lambda: self.ctl.control_change("A", 1, 200, 0)):
            with self.assertRaises(Sd80Error):
                call()

    def test_disconnected_is_reported(self):
        rig = Rig(connected=False)
        try:
            out = rig.ctl.set_channel("A", 1, "sol-001-00")
            self.assertFalse(out["sent"])
            self.assertIn("NOT CONNECTED", out["warning"])
            rig.backend.detect_sd80 = lambda: {"A": None, "B": None}   # no hardware here
            init = rig.ctl.init("native")
            self.assertFalse(init["connected"])
            self.assertIn("NOT CONNECTED", init["warning"])
            self.assertIsNone(rig.ctl.mode)        # nothing was sent, so nothing is known
            song = rig.tools.call("play_notes", {"channel": 1, "notes": "C4:1", "bpm": 300})
            self.assertFalse(song["sent"])
            self.assertIn("NOT CONNECTED", song["warning"])
        finally:
            rig.close()

    def test_playback_timing_and_order(self):
        spec = SongSpec.model_validate({"name": "t", "bpm": 300, "tracks": [
            {"channel": 1, "notes": "C4:1 C4:1 E4:1"}]})
        out = self.ctl.play_compiled(compile_song(spec, self.rig.db))
        self.assertTrue(out["playing"])
        self.assertTrue(self.ctl.transport()["playing"])
        self.rig.wait_idle()
        notes = [(t, m) for t, m in self.port.log if m[0] in (0x90, 0x80)]
        self.assertEqual([m for _, m in notes], [
            [0x90, 60, 96], [0x80, 60, 0], [0x90, 60, 96], [0x80, 60, 0],
            [0x90, 64, 96], [0x80, 64, 0]])
        t0 = notes[0][0]
        for (t, _), expect in zip(notes, [0, 0.2, 0.2, 0.4, 0.4, 0.6]):
            self.assertAlmostEqual(t - t0, expect, delta=0.03)
        # the transport runs to the end of the bar (4 beats = 0.8 s), not the last note
        self.assertTrue(self.ctl.transport()["playing"])
        time.sleep(0.35)
        self.assertEqual(self.ctl.transport(), {"playing": False, "last": "t"})

    def test_song_updates_state_and_stop_silences(self):
        compiled = compile_song(SongSpec.model_validate(DEMO_SONG), self.rig.db)
        self.ctl.play_compiled(compiled, song_id="demo-tune")
        self.assertEqual(self.ctl.channel_state("A", 2)["instrument_id"], "sol-033-00")
        self.assertEqual(self.ctl.channel_state("A", 1)["volume"], 96)
        self.assertEqual(self.ctl.transport()["song_id"], "demo-tune")
        self.port.clear()
        out = self.ctl.stop()
        self.assertTrue(out["was_playing"])
        self.assertIn([0xB0, 120, 0], self.port.messages)
        self.assertIn([0xB9, 123, 0], self.port.messages)
        before = len(self.port.log)
        time.sleep(0.3)
        self.assertEqual(len(self.port.log), before)             # nothing fires after stop
        self.assertFalse(self.ctl.transport()["playing"])

    def test_start_bar_and_loops(self):
        compiled = compile_song(SongSpec.model_validate(DEMO_SONG), self.rig.db)
        out = self.ctl.play_compiled(compiled, start_bar=3, loops=2)
        self.assertEqual(out["bars"], 2)
        self.assertEqual(out["loops"], 2)
        with self.assertRaises(Sd80Error):
            self.ctl.play_compiled(compiled, start_bar=9)
        self.ctl.stop()

    def test_new_playback_replaces_the_old(self):
        compiled = compile_song(SongSpec.model_validate(DEMO_SONG), self.rig.db)
        self.ctl.play_compiled(compiled)
        short = compile_song(SongSpec.model_validate(
            {"name": "s", "bpm": 300, "tracks": [{"channel": 5, "notes": "C4:1"}]}), self.rig.db)
        self.port.clear()
        self.ctl.play_compiled(short)
        self.rig.wait_idle()
        ons = [m for m in self.port.messages if m[0] & 0xF0 == 0x90]
        self.assertEqual(ons, [[0x94, 60, 96]])

    def test_audition_plays_each_tone_and_restores(self):
        self.ctl.set_channel("A", 1, "con-001-00")
        self.port.clear()
        out = self.ctl.audition(["sol-067-00", "sp1-015-00"], notes="C4:0.5 E4:0.5", bpm=300,
                                gap_beats=0.5)
        self.assertEqual([o["id"] for o in out["order"]], ["sol-067-00", "sp1-015-00"])
        self.assertLess(out["order"][0]["starts_at_s"], out["order"][1]["starts_at_s"])
        self.rig.wait_idle()
        programs = [m for m in self.port.messages if m[0] == 0xC0]
        self.assertEqual(programs, [[0xC0, 66], [0xC0, 14], [0xC0, 0]])   # ... then back
        banks = [m[2] for m in self.port.messages if m[0] == 0xB0 and m[1] == 0]
        self.assertEqual(banks, [98, 80, 97])
        self.assertEqual(self.ctl.channel_state("A", 1)["instrument_id"], "con-001-00")

    def test_audition_demo_phrases_fit_every_tone(self):
        for e in self.rig.db._by_id.values():
            if e.get("same_as"):
                continue
            phrase = self.ctl._demo_phrase(e)
            self.assertTrue(phrase.notes, e["instrument_id"])
            if e["kind"] == "inst" and e.get("range"):
                lo, hi = e["range"]
                inside = sum(lo <= n.note <= hi for n in phrase.notes)
                self.assertGreaterEqual(inside / len(phrase.notes), 0.6, e["instrument_id"])


if __name__ == "__main__":
    unittest.main()
