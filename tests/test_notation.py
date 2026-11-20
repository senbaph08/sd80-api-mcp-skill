import unittest

from _helpers import Rig  # noqa: F401  (puts the project on sys.path)

from sd80ctl import notation
from sd80ctl.notation import NotationError, note_number, parse_grid, parse_notes


def triples(parsed):
    return [(round(n.start, 4), round(n.dur, 4), n.note) for n in parsed.notes]


class NotationTest(unittest.TestCase):
    def test_pitches(self):
        self.assertEqual(note_number("C4"), 60)
        self.assertEqual(note_number("A0"), 21)
        self.assertEqual(note_number("F#3"), 54)
        self.assertEqual(note_number("Bb2"), 46)
        self.assertEqual(note_number("bb2"), 46)
        self.assertEqual(note_number("C-1"), 0)
        self.assertEqual(note_number("60"), 60)
        self.assertIsNone(note_number("H4"))
        self.assertIsNone(note_number("kick"))
        self.assertIsNone(note_number("200"))

    def test_sequence_chords_rests(self):
        p = parse_notes("C4:1 E4:0.5 G4 R:1 C4+E4+G4:2 F#3:1/3")
        self.assertEqual(triples(p), [
            (0, 1, 60), (1, 0.5, 64), (1.5, 1, 67),
            (3.5, 2, 60), (3.5, 2, 64), (3.5, 2, 67), (5.5, 0.3333, 54)])
        self.assertAlmostEqual(p.length, 5.5 + 1 / 3)
        self.assertEqual(p.warnings, [])

    def test_velocity(self):
        p = parse_notes("C4:1@110 D4@pp E4 F4@100:2", default_velocity=90)
        self.assertEqual([n.vel for n in p.notes], [110, 35, 90, 100])
        self.assertEqual(p.notes[3].dur, 2)

    def test_bars_are_checked_and_snapped(self):
        p = parse_notes("C4:1 D4:1 | E4:4 | F4:1")
        self.assertEqual(len(p.warnings), 1)
        self.assertIn("bar 1 has 2 beats", p.warnings[0])
        self.assertEqual(triples(p)[2], (4, 4, 64))     # bar 2 starts on the bar line
        self.assertEqual(p.length, 12)                  # short last bar is padded silently

    def test_multi_bar_values_are_fine(self):
        p = parse_notes("R:8 | G4:2 E4:2 |")
        self.assertEqual(p.warnings, [])
        self.assertEqual(triples(p)[0], (8, 2, 67))
        self.assertEqual(p.length, 12)

    def test_three_four(self):
        p = parse_notes("C4:1 D4:1 E4:1 | F4:3 |", beats_per_bar=3)
        self.assertEqual(p.warnings, [])
        self.assertEqual(p.length, 6)

    def test_ties_and_groups(self):
        p = parse_notes("C4:4~ | C4:2 [D4:0.5 E4:0.5]*2")
        self.assertEqual(triples(p), [(0, 6, 60), (6, 0.5, 62), (6.5, 0.5, 64),
                                      (7, 0.5, 62), (7.5, 0.5, 64)])
        nested = parse_notes("[[C4:0.5]*2 D4:1]*2")
        self.assertEqual(len(nested.notes), 6)
        self.assertEqual(nested.length, 4)

    def test_transpose(self):
        p = parse_notes("C4 60", transpose=12)
        self.assertEqual([n.note for n in p.notes], [72, 72])

    def test_controls(self):
        p = parse_notes("ped=on C4:2 ped=off expr=90 cc74=100 bend=1")
        kinds = [(c.kind, c.number, c.value, c.start) for c in p.controls]
        self.assertEqual(kinds[0], ("cc", 64, 127, 0))
        self.assertEqual(kinds[1], ("cc", 64, 0, 2))
        self.assertEqual(kinds[2], ("cc", 11, 90, 2))
        self.assertEqual(kinds[3], ("cc", 74, 100, 2))
        self.assertEqual(kinds[4][0], "bend")
        self.assertEqual(kinds[4][2], 8192 + round(0.5 * 8191))
        self.assertEqual(p.length, 2)                    # controls take no time

    def test_ramp(self):
        p = parse_notes("expr=40>110:4 C4:4")
        values = [c.value for c in p.controls]
        self.assertEqual(values[0], 40)
        self.assertEqual(values[-1], 110)
        self.assertEqual(values, sorted(values))
        self.assertAlmostEqual(p.controls[-1].start, 4)
        self.assertGreater(len(values), 8)

    def test_drum_names(self):
        table = {"kick": 36, "snare": 38}

        def resolve(name):
            if name not in table:
                raise LookupError(f"no drum key named {name!r}")
            return table[name], None

        p = parse_notes("kick:1 snare:1 kick+snare:2", resolve_drum=resolve)
        self.assertEqual([n.note for n in p.notes], [36, 38, 36, 38])
        with self.assertRaises(NotationError):
            parse_notes("gong:1", resolve_drum=resolve)

    def test_errors_name_the_token(self):
        for bad in ("H4:1", "C4:x", "C4:0", "C4@200", "C4:1 ]", "[ C4:1", "foo=1", "expr=1>2"):
            with self.assertRaises(NotationError, msg=bad):
                parse_notes(bad)
        with self.assertRaises(NotationError) as cm:
            parse_notes("C4:1 Q9:1")
        self.assertIn("Q9", str(cm.exception))

    def test_grid(self):
        res = {"kick": 36, "snare": 38, "chh": 42}
        g = parse_grid({"kick": "x...|x...|x...|x.X.", "snare": "....o.......9...",
                        "chh": "x.x.x.x.x.x.x.x."}, resolve_drum=lambda n: (res[n], None))
        self.assertEqual(g.length, 4.0)
        kicks = [n for n in g.notes if n.note == 36]
        self.assertEqual([n.start for n in kicks], [0, 1, 2, 3, 3.5])
        self.assertEqual(kicks[-1].vel, 122)
        self.assertEqual(sorted(n.vel for n in g.notes if n.note == 38), [60, 126])
        self.assertEqual(g.warnings, [])

    def test_grid_step_numbers_and_problems(self):
        g = parse_grid({"36": "x.x.", "38": ".x"}, step=0.5)
        self.assertEqual(g.length, 2.0)
        self.assertEqual(len(g.warnings), 1)             # rows differ in length
        with self.assertRaises(NotationError):
            parse_grid({"36": "x?x."})
        with self.assertRaises(NotationError):
            parse_grid({"kick": "x..."})                 # names need a drum track

    def test_module_docstring_examples_parse(self):
        for line in ("C4:1", "F#3:0.5  Bb2:1/3  60:2", "C4+E4+G4:2", "R:1", "C4:1@110  C4:1@mf",
                     "C4:2~ | C4:2", "[C2:1 G2:1]*4", "ped=on ped=off", "expr=40>110:4",
                     "expr=90  mod=40  vol=100  pan=64  rev=60  cho=30  cc74=100", "bend=1.5"):
            notation.parse_notes(line)


if __name__ == "__main__":
    unittest.main()
