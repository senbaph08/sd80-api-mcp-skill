import unittest

from _helpers import Rig

from sd80ctl import palettes, tonemeta
from sd80ctl.dictionary import normalize_instrument_id


class DictionaryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rig = Rig()
        cls.db = cls.rig.db

    @classmethod
    def tearDownClass(cls):
        cls.rig.close()

    def ids(self, query, **kw):
        return [i["id"] for i in self.db.search(query, **kw)["items"]]

    # ---- data

    def test_counts(self):
        self.assertEqual(self.db.counts["instruments"], 1280)
        self.assertEqual(self.db.counts["drum_sets"], 36)

    def test_every_tone_is_described(self):
        for e in self.db._by_id.values():
            self.assertIn(e["category"], tonemeta.CATEGORIES, e["instrument_id"])
            self.assertTrue(e["is"], e["instrument_id"])
            self.assertIsInstance(e["tags"], list)
            if e["kind"] == "inst" and e["category"] != "Sound Effects":
                self.assertIsNotNone(e["range"], e["instrument_id"])

    def test_special_sets_are_classified(self):
        special = [e for e in self.db._by_id.values() if e["map"] in ("sp1", "sp2")]
        self.assertEqual(len(special), 256)
        for e in special:
            self.assertNotEqual(e["is"], "Special set tone", e["instrument_id"])
            self.assertTrue(e["mfx"])
        twins = [e for e in special if e.get("same_sound_as")]
        self.assertEqual(len(twins), 68)

    def test_slot_names_reach_every_map(self):
        self.assertEqual(self.db.get("con-068-00")["is"], "Baritone Sax")   # 'Barely Bari'
        self.assertEqual(self.db.get("enh-017-00")["is"], "Drawbar Organ")  # 'Perky Spin'
        self.assertIn("rotary", self.db.get("enh-017-00")["tags"])
        # the Classical qualifier must not leak into the other maps
        self.assertIn("(dark)", self.db.get("cla-001-02")["is"])
        self.assertNotIn("dark", self.db.get("con-001-02")["is"].lower())

    def test_tag_rules_do_not_misfire(self):
        self.assertNotIn("auto-pan", self.db.get("cla-076-00")["tags"])      # Pan Flute
        self.assertNotIn("distortion", self.db.get("cla-094-00")["tags"])    # Metal Pad
        self.assertNotIn("dance", self.db.get("sol-001-02")["tags"])         # European Pf
        self.assertIn("vibrato", self.db.get("sol-058-01")["tags"])          # Trombone2vib

    def test_normalize(self):
        self.assertEqual(normalize_instrument_id("SOL-1-0"), "sol-001-00")
        self.assertEqual(normalize_instrument_id("dcla-1-0"), "dcla-001-00")
        with self.assertRaises(ValueError):
            normalize_instrument_id("piano")

    # ---- search

    def test_role_picks_the_sound_set(self):
        self.assertEqual(self.ids("tenor sax", role="solo")[0], "sol-067-00")
        self.assertEqual(self.ids("tenor sax", role="ensemble")[0], "cla-067-00")
        self.assertTrue(self.ids("tenor sax", role="effect")[0].startswith(("enh", "sp")))

    def test_search_by_what_it_is(self):
        self.assertIn("con-068-00", self.ids("baritone sax"))               # 'Barely Bari'
        self.assertTrue(all(self.db.get(i)["mfx"] for i in self.ids("rotary organ")[:5]))
        self.assertIn("sp2-014-00", self.ids("mellotron"))                  # 'Tape Strings'
        self.assertIn("con-063-00", self.ids("jupiter brass"))

    def test_japanese_queries(self):
        top = self.db.search("エレピ")["items"][0]
        self.assertIn("electric piano", top["tags"])
        self.assertTrue(all("Shaku" in self.db.get(i)["name"] or "Shakuhachi" in
                            self.db.get(i)["is"] for i in self.ids("尺八")))
        self.assertEqual(self.db.get(self.ids("ウッドベース")[0])["is"], "Acoustic Bass")

    def test_typo_and_partial(self):
        r = self.db.search("strngs")
        self.assertTrue(r["total"] > 0)
        self.assertTrue(any("corrected" in h for h in r["hints"]))
        r = self.db.search("jazz upright bass")
        self.assertTrue(r["total"] > 0)

    def test_duplicates_are_hidden(self):
        # PC 113-128 are identical in all four maps: only the Classical one is listed
        self.assertEqual(self.ids("applause"), ["cla-127-00"])
        self.assertEqual(self.ids("applause", map_key="sol"), ["sol-127-00"])

    def test_filters_and_errors(self):
        for item in self.db.search("", category="Bass", limit=50)["items"]:
            self.assertEqual(item["category"], "Bass")
        for bad in (dict(category="Nope"), dict(map_key="xyz"), dict(kind="x"), dict(role="x")):
            with self.assertRaises(ValueError):
                self.db.search("piano", **bad)

    def test_drum_search(self):
        self.assertTrue(all(i.startswith("d") for i in self.ids("brush", kind="drum")))
        r = self.db.search("808 snare", kind="drum_key")
        self.assertTrue(r["total"] >= 1)
        self.assertEqual(r["items"][0]["type"], "drum_key")
        self.assertTrue(all("note" in s for s in r["items"][0]["sets"]))

    # ---- lookups

    def test_resolve(self):
        self.assertEqual(self.db.resolve("St.Piano 1")["instrument_id"], "sol-001-00")
        with self.assertRaises(LookupError) as cm:
            self.db.resolve("grand piano")
        self.assertIn("closest", str(cm.exception))
        with self.assertRaises(LookupError):
            self.db.resolve("sol-999-00")
        with self.assertRaises(LookupError):
            self.db.resolve("sol-001-00", kind="drum")

    def test_drum_key_aliases(self):
        r = self.db.resolve_drum_key
        self.assertEqual(r("dcla-001-00", "kick"), (36, None))
        self.assertEqual(r("dcla-001-00", "ohh"), (46, None))
        self.assertEqual(r("dcla-049-00", "chh")[0], 27)          # orchestra set layout
        self.assertEqual(r("dcla-049-00", "timpani c")[0], 48)
        self.assertEqual(r("denh-025-00", "909 kick")[0], 35)
        self.assertIsNotNone(r("dcla-041-00", "clap")[1])         # brush set has no clap
        self.assertIsNotNone(r("dcla-001-00", "99")[1])
        with self.assertRaises(LookupError):
            r("dcla-001-00", "theremin")

    def test_variants_and_browse(self):
        v = self.db.variants(self.db.get("sol-067-00"))
        self.assertEqual(set(v["other_maps"]), {"cla-067-00", "con-067-00", "enh-067-00"})
        b = self.db.browse("Reed")
        self.assertEqual(b["slots"][0]["slot"], "065-00")
        self.assertIn("categories", self.db.browse())
        self.assertIn("sets", self.db.browse("Drum Kit"))

    def test_ratings_persist_and_rank(self):
        before = self.ids("alto sax")
        self.assertNotEqual(before[0], "con-066-00")
        self.db.set_note("con-066-00", rating=2, note="airy")
        self.assertEqual(self.ids("alto sax")[0], "con-066-00")
        self.db.set_note(before[0], rating=-1)
        self.assertEqual(self.ids("alto sax")[-1], before[0])
        reloaded = type(self.db)(notes_path=self.db.notes_path)
        self.assertEqual(reloaded.view(reloaded.get("con-066-00"))["user_note"], "airy")
        self.db.set_note("con-066-00", rating=0, note="")
        self.db.set_note(before[0], rating=0)
        self.assertEqual(self.db.rated(), [])

    def test_palettes_are_consistent(self):
        self.assertEqual(palettes.validate(self.db), [])
        self.assertEqual(palettes.find("ジャズ").key, "jazz_trio")
        self.assertEqual(palettes.find("orchestral").key, "orchestra")
        self.assertIsNone(palettes.find("zzz"))
        described = palettes.describe(palettes.find("rock"), self.db)
        self.assertTrue(all(t["channel"] <= 3 for t in described["tracks"] if t.get("mfx")))


if __name__ == "__main__":
    unittest.main()
