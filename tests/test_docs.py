"""The examples printed in the docs must keep working: every
`POST /tools/<name> {json}` and curl example is run against a fake port."""

import json
import re
import unittest

from _helpers import ROOT, Rig

from sd80ctl.tools import SKILL_DIR, Toolbox


def tool_examples(text: str):
    """Yield (tool, arguments) for 'POST /tools/<name> {...}' examples."""
    for m in re.finditer(r"POST /tools/(\w+)\s+(\{)", text):
        start = m.start(2)
        depth, i = 0, start
        while True:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
            if depth == 0:
                break
        raw = text[start:i]
        if "{...}" not in raw:          # '{...}' marks a placeholder, not an example
            yield m.group(1), json.loads(raw)


def curl_examples(text: str):
    pattern = r"/tools/(\w+)[^\n]*(?:\\\n[^\n]*)*?-d ['\"](\{.*?\})['\"]\s*$"
    for m in re.finditer(pattern, text, re.M):
        yield m.group(1), json.loads(m.group(2).replace('\\"', '"'))


class DocsTest(unittest.TestCase):
    def setUp(self):
        self.rig = Rig()

    def tearDown(self):
        self.rig.close()

    def run_examples(self, examples, minimum):
        count = 0
        for tool, args in examples:
            out = self.rig.tools.call(tool, args)
            if isinstance(out, dict):
                self.assertNotIn("warnings", out, f"{tool} {args}")
            count += 1
        self.rig.tools.call("stop_playback", {})
        self.assertGreaterEqual(count, minimum)

    def test_llm_api_guide(self):
        text = (ROOT / "docs" / "LLM_API_GUIDE.md").read_text(encoding="utf-8")
        self.run_examples(tool_examples(text), 6)

    def test_curl_examples(self):
        for name, minimum in (("docs/REMOTE_SETUP.md", 2), ("README.md", 1)):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.run_examples(curl_examples(text), minimum)

    def test_bundled_demo_song(self):
        demo = json.loads((SKILL_DIR / "assets" / "jazz-trio-demo.json").read_text("utf-8"))
        out = self.rig.tools.call("play_song", {**demo, "dry_run": True})
        self.assertEqual(out["ok"], "no problems found")
        self.assertEqual(out["summary"]["bars"], 8)

    def test_docs_name_only_real_tools(self):
        names = set(Toolbox.TOOL_NAMES)
        for path in [ROOT / "README.md", ROOT / "docs" / "LLM_API_GUIDE.md",
                     ROOT / "docs" / "REMOTE_SETUP.md", *SKILL_DIR.rglob("*.md")]:
            text = path.read_text(encoding="utf-8")
            for tool in re.findall(r"/tools/(\w+)", text):
                self.assertIn(tool, names, f"{path.name} mentions /tools/{tool}")
            for tool in re.findall(r"mcp__sd80__(\w+)", text):
                if tool != "":
                    self.assertIn(tool, names, f"{path.name} mentions mcp__sd80__{tool}")
            for old in ("create_and_play_song", "set_drum_set", "set_channel_mix",
                        "get_device_state", "stop_transport", "list_categories"):
                self.assertNotIn(old, text, f"{path.name} still mentions the old tool {old}")


if __name__ == "__main__":
    unittest.main()
