import asyncio
import json
import runpy
import unittest
from pathlib import Path

from _helpers import DEMO_SONG, ROOT, Rig

from sd80ctl.mcp_server import build_mcp_server
from sd80ctl.tools import GUIDE_TOPICS, SKILL_DIR, Toolbox, ToolFailure, render


class ToolboxTest(unittest.TestCase):
    def setUp(self):
        self.rig = Rig()
        self.tools = self.rig.tools

    def tearDown(self):
        self.rig.close()

    def call(self, name, **args):
        return self.tools.call(name, args)

    def test_every_tool_is_documented(self):
        for name in Toolbox.TOOL_NAMES:
            fn = getattr(self.tools, name)
            self.assertGreater(len(fn.__doc__ or ""), 60, name)

    def test_status_is_compact(self):
        self.call("set_channel", channel=1, instrument_id="sol-001-00", reverb=55)
        st = self.call("sd80_status")
        self.assertEqual(st["channels_in_use"], [
            {"channel": "A1", "tone": "sol-001-00 St.Piano 1", "volume": 100, "pan": 64,
             "reverb": 55}])
        self.assertIn("hint", st)                       # mode unknown until sd80_init
        self.call("sd80_init")
        st = self.call("sd80_status")
        self.assertEqual(st["mode"], "native")
        self.assertEqual(st["channels_in_use"], [])

    def test_tone_tools(self):
        r = self.call("search_instruments", query="tenor sax", role="solo", limit=3)
        self.assertEqual(r["items"][0]["id"], "sol-067-00")
        info = self.call("get_instrument", instrument_id="sol-067-00")
        self.assertIn("writing_tip", info)
        self.assertIn("con-067-00", info["alternatives"]["other_maps"])
        kit = self.call("get_instrument", instrument_id="dsol-041-00", key_query="swirl")
        self.assertEqual(kit["keys"], {"40": "Brush Swirl"})
        self.assertIn("mfx_note", self.call("get_instrument", instrument_id="sp1-015-00"))
        self.assertEqual(len(self.call("suggest_palette")["styles"]), 30)
        self.assertEqual(self.call("suggest_palette", style="ジャズ")["style"], "jazz_trio")
        self.assertIn("slots", self.call("browse_instruments", category="Bass"))

    def test_rating_shows_up_in_status(self):
        self.call("rate_instrument", instrument_id="sol-067-00", rating=2, note="smoky")
        rated = self.call("sd80_status")["rated_tones"]
        self.assertEqual((rated[0]["id"], rated[0]["rating"], rated[0]["user_note"]),
                         ("sol-067-00", 2, "smoky"))

    def test_failures_tell_how_to_fix(self):
        cases = [
            ("get_instrument", dict(instrument_id="sol-999-00"), "unknown instrument"),
            ("suggest_palette", dict(style="zzz"), "available:"),
            ("search_instruments", dict(query="x", category="Nope"), "use one of"),
            ("play_notes", dict(channel=1), "give notes"),
            ("play_notes", dict(channel=1, notes="Q9:1"), "cannot read"),
            ("play_notes", dict(channel=99, notes="C4"), "channel"),
            ("play_song", dict(), "either song"),
            ("play_song", dict(song_id="nope"), "unknown song"),
            ("play_song", dict(song={"name": "x", "tracks": [
                {"channel": 1, "instrument": "x", "notes": "C4"}]}), "unknown field"),
            ("set_channel", dict(channel=1), "nothing to do"),
            ("nope", dict(), "unknown tool"),
        ]
        for name, args, needle in cases:
            with self.assertRaises(ToolFailure, msg=name) as cm:
                self.tools.call(name, args)
            self.assertIn(needle, str(cm.exception), name)

    def test_play_notes(self):
        out = self.call("play_notes", channel=1, notes="C4:0.5 E4:0.5 G4:1 | C5:4",
                        instrument_id="sol-001-00", bpm=300)
        self.assertEqual(out["tone"], "sol-001-00 St.Piano 1")
        self.assertEqual((out["notes"], out["range"], out["bars"]), (4, "C4-C5", 2))
        self.assertIn("bar 1 has 2 beats", out["warnings"][0])
        out = self.call("play_notes", channel=10, drums={"kick": "x...x...", "snare": "....x..."},
                        bpm=300)
        self.assertEqual(out["keys"], [36, 38])
        self.call("stop_playback")

    def test_play_song_roundtrip(self):
        dry = self.call("play_song", song=DEMO_SONG, dry_run=True)
        self.assertEqual(dry["ok"], "no problems found")
        self.assertEqual(self.call("list_songs")["songs"], [])           # dry run saves nothing
        out = self.call("play_song", song=DEMO_SONG)
        self.assertEqual((out["song_id"], out["playing"], out["bars"]), ("demo-tune", True, 4))
        self.assertTrue(self.call("sd80_status")["transport"]["playing"])
        self.assertEqual(self.call("list_songs")["songs"][0]["song_id"], "demo-tune")

        swapped = self.call("play_song", song_id="demo-tune", bpm=280, start_bar=3,
                            instruments={"piano": "con-001-00"})
        self.assertEqual(swapped["bars"], 2)
        self.assertIn("con-001-00", swapped["summary"]["tracks"][0]["tone"])
        saved = self.call("get_song", song_id="demo-tune")
        self.assertEqual((saved["bpm"], saved["tracks"][0]["instrument_id"]), (280, "con-001-00"))
        self.assertEqual(self.call("play_song", song=saved, dry_run=True)["ok"],
                         "no problems found")                             # editable round trip
        with self.assertRaises(ToolFailure):
            self.call("play_song", song_id="demo-tune", instruments={"sax": "sol-067-00"})

        midi = self.call("export_midi", song_id="demo-tune")
        self.assertEqual(Path(midi["path"]).read_bytes()[:4], b"MThd")
        self.assertTrue(self.call("stop_playback")["was_playing"])

    def test_guides_exist_and_mention_real_things(self):
        for topic in GUIDE_TOPICS:
            text = self.call("sd80_guide", topic=topic)
            self.assertGreater(len(text), 800, topic)
            self.assertFalse(text.startswith("---"), topic)       # front matter stripped
        import re
        cited = set()
        for path in SKILL_DIR.rglob("*.md"):
            cited |= set(re.findall(r"\bd?(?:cla|con|sol|enh|sp1|sp2)-\d{3}-\d{2}\b",
                                    path.read_text(encoding="utf-8")))
        self.assertGreater(len(cited), 40)
        for iid in cited:
            self.rig.db.get(iid)                                  # raises if a doc cites a ghost
        overview = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        for name in ("sd80_status", "suggest_palette", "search_instruments", "play_song",
                     "audition_instruments", "rate_instrument", "stop_playback"):
            self.assertIn(name, overview)

    def test_skill_examples_compile(self):
        """The song printed in SKILL.md must be valid."""
        text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        start = text.index('{"song": {')
        end = text.index("```", start)
        args = json.loads(text[start:end])
        self.assertEqual(self.call("play_song", dry_run=True, **args)["ok"], "no problems found")

    def test_arranging_patterns_parse(self):
        """Every drum grid row quoted in arranging.md uses valid characters / names."""
        import re
        text = (SKILL_DIR / "references" / "arranging.md").read_text(encoding="utf-8")
        rows = re.findall(r"^  (\w+)\s+([xXo.\-]{8,16})\s*(?:←.*|※.*)?$", text, re.M)
        self.assertGreater(len(rows), 20)
        for name, row in rows:
            self.call("play_song", dry_run=True, song={"name": "p", "tracks": [
                {"channel": 10, "instrument_id": "dsol-001-00", "drums": {name: row}}]})


class McpServerTest(unittest.TestCase):
    def setUp(self):
        self.rig = Rig()
        self.mcp = build_mcp_server(self.rig.tools)

    def tearDown(self):
        self.rig.close()

    def test_tools_are_registered_with_schemas(self):
        tools = asyncio.run(self.mcp.list_tools())
        self.assertEqual([t.name for t in tools], list(Toolbox.TOOL_NAMES))
        by_name = {t.name: t for t in tools}
        schema = by_name["play_song"].input_schema
        self.assertIn("SongSpec", json.dumps(schema))
        search = by_name["search_instruments"].input_schema["properties"]
        self.assertIn("description", search["role"])
        self.assertTrue(by_name["sd80_status"].annotations.read_only_hint)
        self.assertFalse(by_name["play_song"].annotations.read_only_hint)

    def test_call_returns_compact_text(self):
        result = asyncio.run(self.mcp.call_tool("search_instruments",
                                                {"query": "tenor sax", "role": "solo", "limit": 2}))
        text = result.content[0].text
        self.assertEqual(json.loads(text)["items"][0]["id"], "sol-067-00")
        self.assertLess(text.count("\n"), 12)            # one line per row, not per field

    def test_expected_failures_are_tool_errors(self):
        from mcp.server.mcpserver.exceptions import ToolError
        with self.assertRaises(ToolError) as cm:
            asyncio.run(self.mcp.call_tool("get_instrument", {"instrument_id": "sol-999-00"}))
        self.assertIn("unknown instrument", str(cm.exception))


class RenderAndClientTest(unittest.TestCase):
    def test_render_is_valid_json(self):
        obj = {"total": 2, "items": [{"id": "a"}, {"id": "b"}], "maps": {"x": {"y": 1}},
               "hints": ["h"], "text": "日本語"}
        text = render(obj)
        self.assertEqual(json.loads(text), obj)
        self.assertIn("日本語", text)
        self.assertEqual(render("plain"), "plain")

    def test_skill_client_argument_parsing(self):
        client = runpy.run_path(str(SKILL_DIR / "scripts" / "sd80.py"))
        parse = client["parse_args"]
        self.assertEqual(parse("search_instruments", ["query=tenor sax", "role=solo", "limit=5"]),
                         {"query": "tenor sax", "role": "solo", "limit": 5})
        self.assertEqual(parse("audition_instruments", ['instrument_ids=["a","b"]']),
                         {"instrument_ids": ["a", "b"]})
        song_file = Path(ROOT) / "tests" / "_tmp_song.json"
        song_file.write_text(json.dumps(DEMO_SONG), encoding="utf-8")
        try:
            args = parse("play_song", [f"@{song_file}", "dry_run=true"])
        finally:
            song_file.unlink()
        self.assertEqual(args["song"]["name"], "Demo Tune")
        self.assertIs(args["dry_run"], True)
        self.assertEqual(json.loads(client["render"]({"a": [{"b": 1}]})), {"a": [{"b": 1}]})
        self.assertEqual(client["project_dir"](), Path(ROOT))


if __name__ == "__main__":
    unittest.main()


class AccessGuardTest(unittest.TestCase):
    """Host / token rules of the HTTP front end (sd80ctl.server)."""

    def test_host_rules(self):
        import os
        from sd80ctl import server
        self.assertEqual(server._host_name("LocalHost:8760"), "localhost")
        self.assertEqual(server._host_name("[::1]:8760"), "[::1]")
        self.assertEqual(server._host_name("100.64.0.5"), "100.64.0.5")
        for ok in ("127.0.0.1:8760", "localhost", "[::1]:8760"):
            self.assertTrue(server._host_allowed(ok), ok)
        for bad in ("evil.example:8760", "192.168.1.20:8760", ""):
            self.assertFalse(server._host_allowed(bad), bad)
        old = os.environ.get("SD80_ALLOWED_HOSTS")
        os.environ["SD80_ALLOWED_HOSTS"] = "studio-pc, 192.168.1.20"
        try:
            self.assertTrue(server._host_allowed("192.168.1.20:8760"))
            self.assertTrue(server._host_allowed("STUDIO-PC"))
        finally:
            if old is None:
                os.environ.pop("SD80_ALLOWED_HOSTS")
            else:
                os.environ["SD80_ALLOWED_HOSTS"] = old

    def test_remote_serve_needs_a_token(self):
        import os
        from sd80ctl import cli
        old = os.environ.pop("SD80_MCP_TOKEN", None)
        try:
            with self.assertRaises(SystemExit) as cm:
                cli.main(["serve", "--host", "0.0.0.0", "--port", "1"])
            self.assertEqual(cm.exception.code, 2)
        finally:
            if old is not None:
                os.environ["SD80_MCP_TOKEN"] = old
