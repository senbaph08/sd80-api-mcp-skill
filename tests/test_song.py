import unittest

from _helpers import DEMO_SONG, Rig

from sd80ctl.song import (PRIO_OFF, PRIO_ON, SongError, SongSpec, SongStore, _swing_warp,
                          beats_per_bar, compile_song, to_midi_file)


class SongTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rig = Rig()
        cls.db = cls.rig.db

    @classmethod
    def tearDownClass(cls):
        cls.rig.close()

    def compile(self, raw):
        return compile_song(SongSpec.model_validate(raw), self.db)

    def notes_on(self, compiled, track):
        return [(round(ev.beat, 4), ev.msg[1]) for ev in compiled.events
                if ev.track == track and ev.prio == PRIO_ON]

    def test_time_signature(self):
        self.assertEqual(beats_per_bar("4/4"), 4)
        self.assertEqual(beats_per_bar("3/4"), 3)
        self.assertEqual(beats_per_bar("6/8"), 3)
        with self.assertRaises(SongError):
            beats_per_bar("4/3")

    def test_sections_loop_to_fill(self):
        c = self.compile(DEMO_SONG)
        self.assertEqual(c.total_beats, 16)
        self.assertEqual(c.summary["bars"], 4)
        self.assertEqual(c.warnings, [])
        self.assertEqual(c.summary["sections"], [
            {"section": "A", "from_bar": 1, "bars": 2}, {"section": "A", "from_bar": 3, "bars": 2}])
        kicks = [b for b, n in self.notes_on(c, 2) if n == 36]
        # 1-bar grid, 2-bar section, played twice -> 4 bars of the pattern
        self.assertEqual(kicks, [0, 2, 2.5, 4, 6, 6.5, 8, 10, 10.5, 12, 14, 14.5])
        rows = {r["track"]: r for r in c.summary["tracks"]}
        self.assertEqual(rows["bass"]["range"], "C2-G2")
        self.assertEqual(rows["drums"]["keys"], [36, 38, 42])

    def test_setup_messages(self):
        c = self.compile(DEMO_SONG)
        piano = [m for g, m, i in c.setup if i == 0]
        self.assertEqual(piano, [[0xB0, 121, 0], [0xB0, 0, 98], [0xB0, 32, 0], [0xC0, 0],
                                 [0xB0, 7, 96]])
        drums = [m for g, m, i in c.setup if i == 2]
        self.assertIn([0xB9, 0, 106], drums)

    def test_note_off_sorts_before_note_on(self):
        c = self.compile({"name": "t", "tracks": [{"channel": 1, "notes": "C4:1 C4:1"}]})
        at_one = [ev.prio for ev in c.events if abs(ev.beat - 1) < 1e-9]
        self.assertEqual(at_one, [PRIO_OFF, PRIO_ON])

    def test_flat_content_repeat_and_voices(self):
        c = self.compile({"name": "t", "tracks": [
            {"channel": 1, "notes": ["C5:2", "C3:1 G3:1"], "repeat": 2}]})
        self.assertEqual(sorted(self.notes_on(c, 0)),
                         [(0, 48), (0, 72), (1, 55), (2, 48), (2, 72), (3, 55)])

    def test_loop_false_and_section_options(self):
        c = self.compile({"name": "t", "tracks": [
            {"name": "a", "channel": 1}, {"name": "d", "channel": 10}],
            "sections": {"S": {"bars": 2, "parts": {
                "a": {"notes": "C4:1", "loop": False},
                "d": {"kick": "x.x.", "step": 0.5}}}}})
        self.assertEqual(self.notes_on(c, 0), [(0, 60)])
        self.assertEqual([b for b, _ in self.notes_on(c, 1)], [0, 1, 2, 3, 4, 5, 6, 7])

    def test_flat_and_sections_combine(self):
        c = self.compile({"name": "t", "tracks": [
            {"name": "lead", "channel": 1, "notes": "R:4 | G4:4"},
            {"name": "bass", "channel": 2}],
            "sections": {"A": {"bars": 2, "parts": {"bass": "C2:1"}}}})
        self.assertEqual(self.notes_on(c, 0), [(4, 67)])
        self.assertEqual(len(self.notes_on(c, 1)), 8)

    def test_part_keys_accept_channel_names(self):
        c = self.compile({"name": "t", "tracks": [{"channel": 3}, {"channel": 10}],
                          "sections": {"A": {"parts": {"ch3": "C4:4", "10": {"kick": "x..."}}}}})
        self.assertEqual(self.notes_on(c, 0), [(0, 60)])
        # the 1-beat kick grid loops to fill the 1-bar section
        self.assertEqual(self.notes_on(c, 1), [(0, 36), (1, 36), (2, 36), (3, 36)])

    def test_warnings(self):
        c = self.compile({"name": "t", "tracks": [
            {"name": "bass", "channel": 2, "instrument_id": "sol-033-00", "notes": "C2:1 C6:1 | "},
            {"name": "gtr", "channel": 5, "instrument_id": "enh-031-00", "notes": "E2:4"},
            {"name": "empty", "channel": 6}]})
        text = " / ".join(c.warnings)
        self.assertIn("bar 1 has 2 beats", text)
        self.assertIn("outside the typical range", text)
        self.assertIn("MFX tone", text)
        self.assertIn("con-031-00", text)             # offers the non-MFX alternative
        self.assertIn("'empty' has no notes", text)

    def test_mfx_on_channels_1_to_3_is_fine(self):
        c = self.compile({"name": "t", "tracks": [
            {"channel": 2, "instrument_id": "enh-031-00", "notes": "E2:4"}]})
        self.assertEqual(c.warnings, [])

    def test_drum_names_follow_the_selected_set(self):
        c = self.compile({"name": "t", "tracks": [
            {"channel": 10, "instrument_id": "dcla-049-00", "notes": "chh:1 timpani_c:1"}]})
        self.assertEqual([n for _, n in self.notes_on(c, 0)], [27, 48])
        with self.assertRaises(SongError):
            self.compile({"name": "t", "tracks": [{"channel": 1, "drums": {"kick": "x"}}]})

    def test_gate_and_swing(self):
        c = self.compile({"name": "t", "swing": 1, "tracks": [
            {"channel": 1, "gate": 0.5, "notes": "C4:0.5 D4:0.5"}]})
        ons = [ev.beat for ev in c.events if ev.prio == PRIO_ON]
        self.assertAlmostEqual(ons[1], 2 / 3)          # off-beat 8th lands on the triplet
        self.assertAlmostEqual(_swing_warp(1.0, 1), 1.0)
        offs = [ev.beat for ev in c.events if ev.prio == PRIO_OFF]
        self.assertAlmostEqual(offs[0], 1 / 3)         # half of the swung first 8th

    def test_humanize_is_deterministic(self):
        raw = {"name": "h", "humanize": 1, "tracks": [{"channel": 1, "notes": "[C4:1]*8"}]}
        a, b = self.compile(raw), self.compile(raw)
        self.assertEqual([(e.beat, e.msg) for e in a.events], [(e.beat, e.msg) for e in b.events])
        self.assertGreater(len({e.msg[2] for e in a.events if e.prio == PRIO_ON}), 1)

    def test_errors_explain_themselves(self):
        cases = [
            ({"name": "x", "tracks": [{"channel": 1}]}, "no notes"),
            ({"name": "x", "tracks": [{"channel": 1, "instrument_id": "grand piano",
                                       "notes": "C4"}]}, "closest"),
            ({"name": "x", "tracks": [{"channel": 1}],
              "sections": {"A": {"parts": {"pno": "C4"}}}}, "tracks are: ch1"),
            ({"name": "x", "tracks": [{"channel": 1, "notes": "C4"}],
              "sections": {"A": {"parts": {"ch1": "C4"}}}, "arrangement": ["B"]}, "not defined"),
            ({"name": "x", "tracks": [{"name": "a", "channel": 1, "notes": "C4"},
                                      {"name": "A", "channel": 2}]}, "unique"),
        ]
        for raw, needle in cases:
            with self.assertRaises(SongError) as cm:
                self.compile(raw)
            self.assertIn(needle, str(cm.exception))

    def test_legacy_note_events(self):
        c = self.compile({"name": "t", "tracks": [{"channel": 1, "notes": [
            {"note": 60, "start_beats": 0, "dur_beats": 0.5, "velocity": 100},
            {"note": "E4", "start_beats": 1}]}]})
        self.assertEqual(self.notes_on(c, 0), [(0, 60), (1, 64)])

    def test_midi_file(self):
        c = self.compile(DEMO_SONG)
        data = to_midi_file(c)
        self.assertEqual(data[:4], b"MThd")
        self.assertEqual(int.from_bytes(data[10:12], "big"), 4)      # tempo track + 3 tracks
        self.assertEqual(data.count(b"MTrk"), 4)
        self.assertIn(bytes([0xFF, 0x51, 0x03]) + (200000).to_bytes(3, "big"), data)  # 300 bpm

    def test_midi_file_reads_back(self):
        """Parse the file with an independent reader: every chunk must be
        well-formed and hold exactly the notes of its track, on the beat."""
        c = self.compile(DEMO_SONG)
        data = to_midi_file(c, ppq=480)
        pos = 14
        tracks = []
        while pos < len(data):
            self.assertEqual(data[pos:pos + 4], b"MTrk")
            length = int.from_bytes(data[pos + 4:pos + 8], "big")
            chunk, pos = data[pos + 8:pos + 8 + length], pos + 8 + length
            i = tick = 0
            ons, programs, ended = [], [], False
            while i < len(chunk):
                delta = 0
                while True:
                    b = chunk[i]
                    i += 1
                    delta = (delta << 7) | (b & 0x7F)
                    if not b & 0x80:
                        break
                tick += delta
                status = chunk[i]
                if status == 0xFF:
                    kind, size = chunk[i + 1], chunk[i + 2]
                    ended = ended or kind == 0x2F
                    i += 3 + size
                elif status & 0xF0 in (0xC0, 0xD0):
                    programs.append(chunk[i + 1])
                    i += 2
                else:
                    if status & 0xF0 == 0x90:
                        ons.append((tick, chunk[i + 1]))
                    i += 3
            self.assertTrue(ended)
            tracks.append((ons, programs))
        self.assertEqual(pos, len(data))
        self.assertEqual(tracks[0], ([], []))                         # conductor track
        for idx, (ons, programs) in enumerate(tracks[1:]):
            expect = sorted((round(b * 480), n) for b, n in self.notes_on(c, idx))
            self.assertEqual(sorted(ons), expect)
            self.assertEqual(len(programs), 1)
        self.assertEqual(tracks[1][1], [0])                           # piano: program 0
        self.assertEqual(tracks[3][0][0], (0, 36))                    # kick on the downbeat

    def test_store_roundtrip(self):
        store = SongStore(self.rig.tmp / "songs-roundtrip")
        sid = store.save(SongSpec.model_validate(DEMO_SONG))
        self.assertEqual(sid, "demo-tune")
        self.assertEqual(store.load("demo-tune").bpm, 300)
        self.assertEqual(store.load("Demo Tune").name, "Demo Tune")   # by name too
        self.assertEqual(store.list()[0]["song_id"], "demo-tune")
        jp = store.save(SongSpec.model_validate({**DEMO_SONG, "name": "夜のジャズ"}))
        self.assertRegex(jp, r"^song-[0-9a-f]{6}$")
        with self.assertRaises(SongError):
            store.load("../secret")


if __name__ == "__main__":
    unittest.main()
