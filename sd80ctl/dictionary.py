"""Tone dictionary: load data/instruments.json and help an LLM pick tones.

instrument_id format: {map}-{pc:03d}-{lsb:02d}
  cla/con/sol/enh : Classical/Contemporary/Solo/Enhanced instruments (MSB 96-99)
  sp1/sp2         : Special 1 / Special 2 instruments (MSB 80/81, Native mode only)
  dcla/dcon/dsol/denh : drum sets (MSB 104-107)
pc is the 1-128 instrument number from the official Roland list; the MIDI
program number sent on the wire is pc-1.

Search works on what a tone *is*, not only on its 12-character name: the
index holds the name, its expanded abbreviations, the GM2 slot name, tags
decoded by tonemeta, category and map. Queries may be Japanese.
"""

from __future__ import annotations

import difflib
import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import tonemeta
from .tonemeta import name_tokens, range_text

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DATA_PATH = DATA_DIR / "instruments.json"
NOTES_PATH = DATA_DIR / "user_tone_notes.json"

_ID_RE = re.compile(r"^(d?)(cla|con|sol|enh|sp1|sp2)-(\d{1,3})-(\d{1,2})$", re.IGNORECASE)

MFX_HINT = ("mfx tones (Enhanced / Special) are built around a multi-effect and only "
            "sound as designed on channels 1-3 (the MFX parts with factory settings; "
            "max 3 at once). On other channels they play dry - use the Contemporary / "
            "Solo tone there.")


def normalize_instrument_id(raw: str) -> str:
    """Normalize a user-supplied id to its canonical zero-padded form."""
    m = _ID_RE.match((raw or "").strip())
    if not m:
        raise ValueError(
            f"invalid instrument_id {raw!r}: expected forms like 'cla-001-00', "
            "'sol-067-00', 'sp1-019-00', 'dcla-001-00'")
    drum, map_key, pc, lsb = m.groups()
    return f"{'d' if drum else ''}{map_key.lower()}-{int(pc):03d}-{int(lsb):02d}"


# ---------------------------------------------------------------- query language

# Japanese -> English search words (longest match first)
_JP = {
    "グランドピアノ": "grand piano", "エレクトリックピアノ": "electric piano",
    "エレピ": "electric piano", "ピアノ": "piano", "ローズ": "rhodes",
    "ウーリッツァー": "wurlitzer", "ウーリー": "wurlitzer", "チェンバロ": "harpsichord",
    "ハープシコード": "harpsichord", "クラビネット": "clavinet", "クラビ": "clavinet",
    "チェレスタ": "celesta", "グロッケン": "glockenspiel", "鉄琴": "glockenspiel",
    "オルゴール": "music box", "ビブラフォン": "vibraphone", "ヴィブラフォン": "vibraphone",
    "マリンバ": "marimba", "木琴": "xylophone", "シロフォン": "xylophone",
    "チューブラーベル": "tubular bells", "鐘": "bell", "ベル": "bell",
    "パイプオルガン": "pipe organ", "ハモンド": "hammond", "オルガン": "organ",
    "教会": "church", "アコーディオン": "accordion", "ハーモニカ": "harmonica",
    "バンドネオン": "bandoneon",
    "アコースティックギター": "acoustic guitar", "アコギ": "acoustic guitar",
    "ガットギター": "nylon guitar", "クラシックギター": "nylon guitar",
    "ジャズギター": "jazz guitar", "エレキギター": "electric guitar",
    "エレキ": "electric guitar", "ギター": "guitar", "ナイロン": "nylon",
    "スチール": "steel", "クリーン": "clean", "ミュート": "muted",
    "オーバードライブ": "overdrive", "ディストーション": "distortion",
    "歪み": "distortion", "歪んだ": "distortion", "ウクレレ": "ukulele",
    "マンドリン": "mandolin",
    "ウッドベース": "acoustic bass", "コントラバス": "contrabass",
    "フレットレス": "fretless", "スラップ": "slap", "チョッパー": "slap",
    "シンセベース": "synth bass", "ベース": "bass",
    "バイオリン": "violin", "ヴァイオリン": "violin", "ビオラ": "viola",
    "ヴィオラ": "viola", "チェロ": "cello", "ストリングス": "strings",
    "弦楽": "strings", "弦": "strings", "ピチカート": "pizzicato",
    "ピッツィカート": "pizzicato", "トレモロ": "tremolo", "ハープ": "harp",
    "ティンパニ": "timpani",
    "合唱": "choir", "コーラス": "choir", "クワイア": "choir", "ボイス": "voice",
    "ボーカル": "voice", "オーケストラヒット": "orchestra hit", "オケヒ": "orchestra hit",
    "オーケストラ": "orchestra",
    "トランペット": "trumpet", "トロンボーン": "trombone", "チューバ": "tuba",
    "ホルン": "french horn", "シンセブラス": "synth brass", "ブラス": "brass",
    "金管": "brass",
    "サクソフォン": "sax", "サックス": "sax", "ソプラノ": "soprano", "アルト": "alto",
    "テナー": "tenor", "バリトン": "baritone", "オーボエ": "oboe",
    "イングリッシュホルン": "english horn", "ファゴット": "bassoon",
    "バスーン": "bassoon", "クラリネット": "clarinet", "木管": "woodwind",
    "ピッコロ": "piccolo", "パンフルート": "pan flute", "フルート": "flute",
    "リコーダー": "recorder", "尺八": "shakuhachi", "口笛": "whistle",
    "オカリナ": "ocarina", "笛": "flute",
    "シンセリード": "synth lead", "リード": "lead", "矩形波": "square",
    "スクエア": "square", "ノコギリ波": "saw", "鋸波": "saw", "サイン波": "sine",
    "正弦波": "sine", "チップチューン": "square", "ファミコン": "square",
    "シンセパッド": "synth pad", "パッド": "pad", "シンセサイザー": "synth",
    "シンセ": "synth", "アナログ": "analog",
    "シタール": "sitar", "バンジョー": "banjo", "三味線": "shamisen",
    "大正琴": "taisho koto", "琴": "koto", "箏": "koto", "カリンバ": "kalimba",
    "バグパイプ": "bag pipe", "フィドル": "fiddle", "和楽器": "japanese",
    "和風": "japanese", "民族": "ethnic", "インド": "indian", "ケルト": "celtic",
    "和太鼓": "taiko", "太鼓": "taiko", "スチールドラム": "steel drums",
    "ウッドブロック": "woodblock", "カスタネット": "castanet",
    "ドラムセット": "drum set", "ドラムス": "drum", "ドラム": "drum",
    "ブラシ": "brush", "ジャズ": "jazz", "ロック": "rock", "テクノ": "techno",
    "ダンス": "dance", "ファンク": "funk", "ブルース": "blues", "ゴスペル": "gospel",
    "カントリー": "country", "クラシック": "orchestral",
    "バスドラ": "kick", "キック": "kick", "スネア": "snare", "ハイハット": "hihat",
    "シンバル": "cymbal", "クラッシュ": "crash", "ライド": "ride", "タム": "tom",
    "クラップ": "clap", "手拍子": "clap", "タンバリン": "tambourine",
    "カウベル": "cowbell", "コンガ": "conga", "ボンゴ": "bongo",
    "シェイカー": "shaker", "トライアングル": "triangle",
    "明るい": "bright", "暗い": "dark", "暖かい": "warm", "温かい": "warm",
    "柔らかい": "soft", "やわらかい": "soft", "太い": "fat", "硬い": "hard",
    "ステレオ": "stereo", "ソロ": "solo", "ロータリー": "rotary", "レスリー": "rotary",
    "フェイザー": "phaser", "ディレイ": "delay", "ワウ": "wah", "ビブラート": "vibrato",
    "効果音": "sound effects", "雨": "rain", "雷": "thunder", "鳥": "bird",
    "電話": "telephone", "拍手": "applause", "笑い声": "laughing", "足音": "footsteps",
    "銃声": "gunshot", "爆発": "explosion", "ヘリコプター": "helicopter",
    "サイレン": "siren", "列車": "train", "電車": "train",
}
_JP_KEYS = sorted(_JP, key=len, reverse=True)

_PHRASES = {
    "classical guitar": "nylon guitar", "spanish guitar": "nylon guitar",
    "8-bit": "square", "8bit": "square", "chip tune": "square", "chiptune": "square",
    "hi hat": "hihat", "hi-hat": "hihat", "bass drum": "kick", "tr-808": "808",
    "tr-909": "909", "tb-303": "303", "e-piano": "electric piano",
    "sound effect": "sfx", "sound effects": "sfx",
}

# token -> alternative phrases (the token itself is always tried first)
_SYNONYMS = {
    "sax": ["saxophone"], "saxophone": ["sax"], "keys": ["piano"], "keyboard": ["piano"],
    "leslie": ["rotary"], "strat": ["stratocaster"], "tele": ["telecaster"],
    "vocal": ["voice", "choir"], "vocals": ["voice", "choir"], "voices": ["voice", "choir"],
    "distorted": ["distortion"], "overdriven": ["overdrive"], "synthesizer": ["synth"],
    "orchestra": ["orchestral"], "cinematic": ["orchestral", "soundtrack"],
    "hihat": ["hi hat", "hi ha"], "hat": ["hi hat", "hi ha"], "bd": ["kick"],
    "kick": ["bd"], "sd": ["snare"], "sfx": ["sound effects"], "fx": ["effects"],
    "electro": ["electric"], "mellow": ["soft", "warm"], "heavy": ["hard", "distortion"],
    "lofi": ["vintage"], "retro": ["vintage"], "analogue": ["analog"],
    "upright": ["acoustic"], "flutes": ["flute"], "horns": ["horn"],
    "celli": ["cello"], "violins": ["violin", "strings"], "trumpets": ["trumpet", "brass"],
    "wurli": ["wurlitzer"], "hammond": ["drawbar"], "b3": ["drawbar"],
    "nylon": ["gut"], "funky": ["funk"], "jazzy": ["jazz"], "rhythm": ["rythm"],
}

_STOP = {"a", "an", "the", "sound", "sounds", "tone", "tones", "instrument",
         "instruments", "patch", "for", "with", "of", "like", "style", "and",
         "or", "in", "to", "some", "good", "nice", "best", "type", "kind"}

_ROLE_ALIASES = {
    "solo": "solo", "lead": "solo", "melody": "solo", "featured": "solo",
    "ensemble": "ensemble", "backing": "ensemble", "accompaniment": "ensemble",
    "blend": "ensemble", "section": "ensemble", "pad": "ensemble",
    "realistic": "realistic", "natural": "realistic", "acoustic": "realistic",
    "expressive": "realistic",
    "effect": "effect", "fx": "effect", "mfx": "effect", "hero": "effect",
}
_ROLE_BIAS = {
    None: {"sol": 3, "con": 3, "enh": 1, "sp1": 1, "sp2": 1, "cla": 0},
    "solo": {"sol": 8, "enh": 5, "sp1": 5, "sp2": 5, "con": 3, "cla": 0},
    "ensemble": {"cla": 8, "con": 7, "sol": 3, "enh": 0, "sp1": 0, "sp2": 0},
    "realistic": {"con": 8, "sol": 6, "cla": 3, "enh": 2, "sp1": 2, "sp2": 2},
    "effect": {"enh": 8, "sp1": 8, "sp2": 8, "sol": 2, "con": 1, "cla": 0},
}
_MAP_ORDER = ["sol", "con", "cla", "enh", "sp1", "sp2", "dsol", "dcon", "dcla", "denh"]

# drum-name aliases: name -> (preferred GM key, regex that must match the key name)
_DRUM_ALIASES: dict[str, tuple[int, str]] = {
    "kick": (36, r"kick|\bbd\b"), "bd": (36, r"kick|\bbd\b"),
    "bassdrum": (36, r"kick|\bbd\b"), "kick2": (35, r"kick|\bbd\b"),
    "snare": (38, r"snare|\bsd\b|\bsn\b|brush tap"), "sd": (38, r"snare|\bsd\b|\bsn\b|brush tap"),
    "snare2": (40, r"snare|\bsd\b|\bsn\b|brush"), "esnare": (40, r"snare|\bsd\b|\bsn\b"),
    "rim": (37, r"stick|rim"), "rimshot": (37, r"stick|rim"), "sidestick": (37, r"stick|rim"),
    "stick": (37, r"stick|rim"), "clap": (39, r"clap"), "handclap": (39, r"clap"),
    "chh": (42, r"closed ?hi"), "hh": (42, r"closed ?hi"), "hat": (42, r"closed ?hi"),
    "hihat": (42, r"closed ?hi"), "closedhat": (42, r"closed ?hi"),
    "closedhihat": (42, r"closed ?hi"),
    "phh": (44, r"pedal|closed ?hi"), "pedal": (44, r"pedal|closed ?hi"),
    "pedalhat": (44, r"pedal|closed ?hi"),
    "ohh": (46, r"open ?hi"), "openhat": (46, r"open ?hi"), "openhihat": (46, r"open ?hi"),
    "crash": (49, r"crash|cymbal|concert cym"), "crash1": (49, r"crash|cymbal"),
    "crash2": (57, r"crash|cymbal|concert cym"),
    "ride": (51, r"ride"), "ride1": (51, r"ride"), "ride2": (59, r"ride|cym"),
    "ridebell": (53, r"bell"), "bell": (53, r"bell"),
    "china": (52, r"china"), "splash": (55, r"splash"),
    "tom1": (50, r"tom"), "tom2": (48, r"tom"), "tom3": (47, r"tom"),
    "tom4": (45, r"tom"), "tom5": (43, r"tom"), "tom6": (41, r"tom"),
    "hitom": (50, r"tom"), "hightom": (50, r"tom"), "midtom": (47, r"tom"),
    "lowtom": (45, r"tom"), "floortom": (43, r"tom"), "ftom": (43, r"tom"),
    "tamb": (54, r"tamb"), "tambourine": (54, r"tamb"), "cowbell": (56, r"cowbell"),
    "vibraslap": (58, r"vibra"), "hibongo": (60, r"bongo"), "bongo": (60, r"bongo"),
    "lobongo": (61, r"bongo"), "muteconga": (62, r"conga"), "conga": (63, r"conga"),
    "hiconga": (63, r"conga"), "loconga": (64, r"conga"), "hitimbale": (65, r"timbale"),
    "timbale": (65, r"timbale"), "lotimbale": (66, r"timbale"), "hiagogo": (67, r"agogo"),
    "agogo": (67, r"agogo"), "loagogo": (68, r"agogo"), "cabasa": (69, r"cabasa"),
    "maracas": (70, r"maracas"), "whistle": (71, r"whistle"), "guiro": (73, r"guiro"),
    "claves": (75, r"clave"), "clave": (75, r"clave"), "woodblock": (76, r"wood"),
    "hiwoodblock": (76, r"wood"), "lowoodblock": (77, r"wood"), "cuica": (79, r"cuica"),
    "mutetriangle": (80, r"triangle"), "triangle": (81, r"triangle"),
    "opentriangle": (81, r"triangle"), "shaker": (82, r"shaker"),
    "jinglebell": (83, r"jingle"), "belltree": (84, r"bell ?tree"),
    "castanets": (85, r"castanet"), "surdo": (87, r"surdo"), "sticks": (31, r"stick"),
    "click": (33, r"click"), "metronome": (33, r"click"),
}


def _clean_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


class InstrumentDB:
    def __init__(self, path: Path | None = None, notes_path: Path | None = None) -> None:
        self.path = path or DATA_PATH
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.meta = raw["meta"]
        if self.meta.get("schema_version") != tonemeta.SCHEMA_VERSION:
            raise RuntimeError(
                f"{self.path} was built by an older version - run: py -m sd80ctl build-db")
        self.maps = raw["maps"]
        self.drum_maps = raw["drum_maps"]
        self.waves = raw.get("waves", [])
        self._by_id: dict[str, dict] = {}
        for e in raw["instruments"] + raw["drum_sets"]:
            self._by_id[e["instrument_id"]] = e
        self._index: dict[str, dict] = {iid: self._build_index(e)
                                        for iid, e in self._by_id.items()}
        self._vocab = sorted({w for ix in self._index.values()
                              for w in ix["name"] | ix["exp"] | ix["is"] | ix["tags"]
                              if len(w) >= 4 and not w.isdigit()})
        self._drum_keys: list[dict] = []
        for s in raw["drum_sets"]:
            if s.get("same_as"):
                continue
            alts = s.get("keys_alt", {})
            for note, name in s["keys"].items():
                alt = alts.get(note)
                words = set(name_tokens(name)) | set(name_tokens(alt or ""))
                words |= {w for t in list(words)
                          for w in tonemeta.ABBREVIATIONS.get(t, "").split()}
                self._drum_keys.append({
                    "note": int(note), "name": name.strip(), "alt_name": alt,
                    "instrument_id": s["instrument_id"], "set_name": s["name"].strip(),
                    "_words": words,
                })
        self.notes_path = notes_path or NOTES_PATH
        self._notes_lock = threading.Lock()
        self._notes: dict[str, dict] = {}
        if self.notes_path.exists():
            try:
                self._notes = json.loads(self.notes_path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                self._notes = {}

    @staticmethod
    def _build_index(e: dict) -> dict:
        name = set(name_tokens(e["name"]))
        exp: set[str] = set()
        for t in name:
            exp.update(tonemeta.ABBREVIATIONS.get(t, "").split())
        what = set(name_tokens(e.get("is", "")))
        for extra in (e.get("gm2_name"), e.get("ins_alias")):
            what.update(name_tokens(extra or ""))
        tags: set[str] = set()
        for t in e.get("tags", []):
            tags.update(name_tokens(t))
        cat = set(name_tokens(e.get("category", "")))
        cat.update(name_tokens(e.get("map_name", "")))
        cat.add(e["map"])
        return {"name": name, "exp": exp, "is": what, "tags": tags, "cat": cat,
                "norm": " ".join(name_tokens(e["name"]))}

    # ------------------------------------------------------------- lookups

    @property
    def counts(self) -> dict:
        return dict(self.meta.get("counts", {}))

    def get(self, instrument_id: str) -> dict:
        iid = normalize_instrument_id(instrument_id)
        entry = self._by_id.get(iid)
        if entry is None:
            raise KeyError(iid)
        return entry

    def resolve(self, ref: str, kind: str | None = None) -> dict:
        """Find a tone by instrument_id or by its exact name.

        Raises LookupError with close suggestions so a caller (an LLM) can
        correct itself in one step.
        """
        ref = (ref or "").strip()
        try:
            entry = self.get(ref)
        except ValueError:
            entry = None
            want = " ".join(name_tokens(ref))
            hits = [e for iid, e in self._by_id.items()
                    if self._index[iid]["norm"] == want and not e.get("same_as")
                    and not e.get("same_sound_as")]
            if kind:
                hits = [e for e in hits if e["kind"] == kind] or hits
            if len(hits) == 1:
                entry = hits[0]
            elif len(hits) > 1:
                raise LookupError(
                    f"{ref!r} names {len(hits)} tones - pass an instrument_id: "
                    + ", ".join(f"{e['instrument_id']} ({e['map_name']})" for e in hits[:8]))
        except KeyError:
            entry = None
        if entry is None:
            close = self.search(ref, kind=kind or "any", limit=5)["items"]
            tail = ("; closest: " + ", ".join(f"{c['id']} {c['name']}" for c in close)
                    if close else "; use search_instruments to find a valid id")
            raise LookupError(f"unknown instrument {ref!r}{tail}")
        if kind and entry["kind"] != kind:
            want = "a drum set (ids start with d, e.g. dcla-001-00)" if kind == "drum" \
                else "an instrument, not a drum set"
            raise LookupError(f"{entry['instrument_id']} {entry['name'].strip()} is not {want}")
        return entry

    def categories(self) -> list[dict]:
        counts: dict[str, int] = {}
        for e in self._by_id.values():
            if e.get("same_as"):
                continue
            counts[e["category"]] = counts.get(e["category"], 0) + 1
        return [{"category": c, "tones": counts.get(c, 0),
                 "contains": tonemeta.CATEGORY_HINT.get(c, "")}
                for c in tonemeta.CATEGORIES if counts.get(c)]

    # ------------------------------------------------------------- views

    def view(self, e: dict, detail: bool = False) -> dict:
        """Compact description of a tone for search results (detail=False) or
        for get_instrument (detail=True)."""
        v = {"id": e["instrument_id"], "name": e["name"].strip(),
             "map": e["map_name"], "category": e["category"], "is": e.get("is", "")}
        tags = [t for t in e.get("tags", []) if t != "mfx"]
        if tags:
            v["tags"] = tags if detail else tags[:6]
        if e.get("range"):
            v["range"] = range_text(e["range"])
        if e.get("mfx"):
            v["mfx"] = True
        if e.get("guess"):
            v["guess"] = True
        note = self._notes.get(e["instrument_id"])
        if note:
            if note.get("rating"):
                v["rating"] = note["rating"]
            if note.get("note"):
                v["user_note"] = note["note"]
        if detail:
            v["kind"] = e["kind"]
            v["bank"] = {"msb": e["bank_msb"], "lsb": e["bank_lsb"], "pc": e["pc"]}
            if e.get("gm2_name"):
                v["gm2_name"] = e["gm2_name"]
            if e.get("ins_alias"):
                v["alias"] = e["ins_alias"]
            if e.get("same_as"):
                v["same_as"] = e["same_as"]
            if e.get("same_sound_as"):
                v["same_sound_as"] = e["same_sound_as"]
        return v

    # ------------------------------------------------------------- query

    @staticmethod
    def _parse_query(q: str) -> tuple[list[str], list[str]]:
        """-> (tokens, ignored fragments)."""
        text = (q or "").lower()
        for jp in _JP_KEYS:
            if jp in text:
                text = text.replace(jp, f" {_JP[jp]} ")
        for phrase, repl in _PHRASES.items():
            if phrase in text:
                text = text.replace(phrase, f" {repl} ")
        ignored = re.findall(r"[^\x00-\x7f]+", text)
        text = re.sub(r"[^\x00-\x7f]+", " ", text)
        tokens = [t for t in name_tokens(text) if t not in _STOP]
        return tokens, ignored

    @staticmethod
    def _alternatives(token: str) -> list[list[str]]:
        alts = [[token]]
        for phrase in _SYNONYMS.get(token, []):
            alts.append(phrase.split())
        abbr = tonemeta.ABBREVIATIONS.get(token)
        if abbr:
            alts.append(abbr.split())
        if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
            alts.append([token[:-1]])
        return alts

    @staticmethod
    def _word_weight(word: str, ix: dict) -> float:
        if word in ix["name"]:
            return 10.0
        if word in ix["is"]:
            return 9.0
        if word in ix["exp"]:
            return 8.0
        if len(word) >= 3:
            for field, w in (("name", 6.0), ("is", 5.0), ("exp", 5.0)):
                for t in ix[field]:
                    if t.startswith(word) or (len(t) >= 4 and word.startswith(t)):
                        return w
        if word in ix["tags"]:
            return 4.0
        if word in ix["cat"]:
            return 3.0
        return 0.0

    def _token_score(self, alts: list[list[str]], ix: dict) -> float:
        best = 0.0
        for phrase in alts:
            weights = [self._word_weight(w, ix) for w in phrase]
            if all(weights):
                best = max(best, sum(weights) / len(weights))
        return best

    def _candidates(self, category: str | None, map_key: str | None, kind: str):
        cat = (category or "").strip().lower()
        mk = (map_key or "").strip().lower()
        for iid, e in self._by_id.items():
            if kind in ("inst", "drum") and e["kind"] != kind:
                continue
            if cat and e["category"].lower() != cat:
                continue
            if mk:
                if e["map"] != mk:
                    continue
            elif e.get("same_as") or e.get("same_sound_as"):
                continue  # duplicates of another tone: hidden unless a map is asked for
            yield iid, e

    def _rank(self, tokens: list[str], role: str | None, category: str | None,
              map_key: str | None, kind: str) -> list[tuple[float, dict]]:
        alts = [self._alternatives(t) for t in tokens]
        bias = _ROLE_BIAS[role]
        query_norm = " ".join(tokens)
        want_wide = "wide" in tokens
        out = []
        for iid, e in self._candidates(category, map_key, kind):
            ix = self._index[iid]
            score = 0.0
            ok = True
            for a in alts:
                s = self._token_score(a, ix)
                if not s:
                    ok = False
                    break
                score += s
            if not ok:
                continue
            if tokens:
                if ix["norm"] == query_norm:
                    score += 6
                elif ix["norm"].startswith(query_norm):
                    score += 2
            score += bias.get(e["map"], 0)
            tags = e.get("tags", [])
            if len(tokens) > 1:  # reward whole phrases ("electric piano", "synth bass")
                if query_norm in " ".join(name_tokens(e.get("is", ""))):
                    score += 3
                score += 4 * sum(1 for t in tags if " " in t and t in query_norm)
            if "wide" in tags and not want_wide:
                score -= 2
            if "key-off noise" in tags:
                score -= 1
            rating = self._notes.get(iid, {}).get("rating", 0)
            score += 4 * rating if rating >= 0 else -12
            out.append((score, e))
        return out

    @staticmethod
    def _sort_key(item: tuple[float, dict]):
        score, e = item
        special = e["map"] in ("sp1", "sp2")
        return (-round(score, 2), e["lsb"] != 0, 500 + e["pc"] if special else e["pc"],
                _MAP_ORDER.index(e["map"]), e["lsb"])

    def search(self, q: str = "", category: str | None = None, map_key: str | None = None,
               kind: str = "any", limit: int = 12, offset: int = 0,
               role: str | None = None) -> dict:
        """Ranked tone search. See the search_instruments tool for the contract."""
        if kind not in ("any", "inst", "drum", "drum_key"):
            raise ValueError("kind must be any | inst | drum | drum_key")
        if category and category.strip().lower() not in {c.lower() for c in tonemeta.CATEGORIES}:
            raise ValueError(f"unknown category {category!r}: use one of "
                             + ", ".join(tonemeta.CATEGORIES))
        all_maps = list(tonemeta.MAP_INFO) + list(tonemeta.DRUM_MAP_INFO)
        if map_key and map_key.strip().lower() not in all_maps:
            raise ValueError(f"unknown map_key {map_key!r}: use one of " + ", ".join(all_maps))
        role_key = None
        if role:
            role_key = _ROLE_ALIASES.get(role.strip().lower())
            if role_key is None:
                raise ValueError("role must be solo | ensemble | realistic | effect")
        limit = max(1, min(int(limit), 100))
        offset = max(0, int(offset))
        tokens, ignored = self._parse_query(q)
        hints: list[str] = []
        if ignored:
            hints.append("ignored words: " + " ".join(ignored))

        if kind == "drum_key":
            return self._search_drum_keys(tokens, map_key, limit, offset, hints)

        ranked = self._rank(tokens, role_key, category, map_key, kind)
        if not ranked and tokens:
            fixed = []
            changed = []
            for t in tokens:
                if any(self._word_weight(w, ix) for ix in self._index.values()
                       for alt in self._alternatives(t) for w in alt):
                    fixed.append(t)
                    continue
                close = difflib.get_close_matches(t, self._vocab, n=1, cutoff=0.75)
                if close:
                    fixed.append(close[0])
                    changed.append(f"{t}->{close[0]}")
            if changed and fixed:
                ranked = self._rank(fixed, role_key, category, map_key, kind)
                if ranked:
                    hints.append("no exact match; corrected " + ", ".join(changed))
        if not ranked and len(tokens) > 1:
            # partial match: keep the tokens that match the most tones
            best: list[tuple[float, dict]] = []
            kept = None
            for drop in range(len(tokens)):
                subset = tokens[:drop] + tokens[drop + 1:]
                r = self._rank(subset, role_key, category, map_key, kind)
                if len(r) > len(best):
                    best, kept = r, tokens[drop]
            if best:
                ranked = best
                hints.append(f"no tone matches every word; ignored {kept!r}")
        if not ranked and tokens and kind == "any":
            keys = self._search_drum_keys(tokens, map_key, limit, offset, hints)
            if keys["total"]:
                return keys

        ranked.sort(key=self._sort_key)
        page = ranked[offset:offset + limit]
        items = [self.view(e) for _, e in page]
        if any(i.get("mfx") for i in items):
            hints.append(MFX_HINT)
        if any(i.get("guess") for i in items):
            hints.append("guess=true: description inferred from the name only - "
                         "audition before relying on it")
        if not ranked:
            hints.append("no match - try fewer / broader words, a category "
                         "(browse_instruments), or the GM instrument name")
        elif len(ranked) > offset + limit:
            hints.append(f"{len(ranked) - offset - limit} more: raise limit / offset, "
                         "or narrow with category, map_key or role")
        maps_present = {e["map"] for _, e in page}
        legend = {tonemeta.MAP_INFO[m]["name"]: tonemeta.MAP_INFO[m]["best_for"]
                  for m in tonemeta.MAP_INFO if m in maps_present}
        result = {"total": len(ranked), "offset": offset, "items": items}
        if legend:
            result["maps"] = legend
        if hints:
            result["hints"] = hints
        return result

    def _search_drum_keys(self, tokens: list[str], map_key: str | None, limit: int,
                          offset: int, hints: list[str]) -> dict:
        alts = [self._alternatives(t) for t in tokens]
        mk = (map_key or "").lower()
        groups: dict[str, dict] = {}
        for k in self._drum_keys:
            if mk and not k["instrument_id"].startswith(mk + "-"):
                continue
            score = 0.0
            ok = True
            for a in alts:
                s = max((1.0 for phrase in a if all(
                    any(w == t or (len(w) >= 3 and t.startswith(w)) for t in k["_words"])
                    for w in phrase)), default=0.0)
                if not s:
                    ok = False
                    break
                score += s
            if not ok:
                continue
            g = groups.setdefault(_clean_key(k["name"]), {
                "type": "drum_key", "key": k["name"], "sets": []})
            g["sets"].append({"id": k["instrument_id"], "set": k["set_name"],
                              "note": k["note"]})
        items = sorted(groups.values(), key=lambda g: (-len(g["sets"]), g["key"]))
        total = len(items)
        page = items[offset:offset + limit]
        for g in page:
            if len(g["sets"]) > 6:
                extra = len(g["sets"]) - 6
                g["sets"] = g["sets"][:6]
                g["more_sets"] = extra
        result = {"total": total, "offset": offset, "items": page}
        if total:
            hints.append("drum keys: select the set on a drum channel, then play the "
                         "note number (or use the key name in notation)")
        else:
            hints.append("no drum key matches - get_instrument(<drum set id>) lists "
                         "every key of a set")
        result["hints"] = hints
        return result

    # ------------------------------------------------------------- browse

    def browse(self, category: str | None = None, map_key: str | None = None) -> dict:
        """Overview (no arguments) or a slot table for one category / map."""
        if not category and not map_key:
            return {
                "categories": self.categories(),
                "maps": {k: {"name": v["name"], "character": v["character"],
                             "best_for": v["best_for"], "mfx": v["mfx"]}
                         for k, v in tonemeta.MAP_INFO.items()},
                "drum_maps": {k: v["character"] for k, v in tonemeta.DRUM_MAP_INFO.items()},
                "id_format": "{map}-{pc:03d}-{lsb:02d}, e.g. sol-001-00 "
                             "(drum sets: dcla / dcon / dsol / denh)",
                "next": "browse_instruments(category=...) lists every tone of a family "
                        "side by side across the four maps",
                "mfx": MFX_HINT,
            }
        cat = (category or "").strip().lower()
        if cat and cat not in {c.lower() for c in tonemeta.CATEGORIES}:
            raise ValueError(f"unknown category {category!r}: use one of "
                             + ", ".join(tonemeta.CATEGORIES))
        mk = (map_key or "").strip().lower()
        all_maps = list(tonemeta.MAP_INFO) + list(tonemeta.DRUM_MAP_INFO)
        if mk and mk not in all_maps:
            raise ValueError(f"unknown map_key {map_key!r}: use one of " + ", ".join(all_maps))

        if cat == "drum kit" or mk.startswith("d"):
            sets = [e for e in self._by_id.values() if e["kind"] == "drum"
                    and not e.get("same_as") and (not mk or e["map"] == mk)]
            sets.sort(key=lambda e: (e["pc"], _MAP_ORDER.index(e["map"])))
            return {"category": "Drum Kit",
                    "sets": [{"id": e["instrument_id"], "name": e["name"].strip(),
                              "is": e["is"], "tags": e["tags"]} for e in sets],
                    "maps": {k: v["character"] for k, v in tonemeta.DRUM_MAP_INFO.items()},
                    "next": "get_instrument(<id>) lists the keys of a set"}

        slots: dict[tuple[int, int], dict] = {}
        special = []
        for e in self._by_id.values():
            if e["kind"] != "inst" or (cat and e["category"].lower() != cat):
                continue
            if mk and e["map"] != mk:
                continue
            if e["map"] in ("sp1", "sp2"):
                row = {"id": e["instrument_id"], "name": e["name"].strip(), "is": e["is"]}
                if e.get("same_sound_as"):
                    row["same_sound_as"] = e["same_sound_as"]
                if e.get("guess"):
                    row["guess"] = True
                special.append(row)
                continue
            row = slots.setdefault((e["pc"], e["lsb"]), {
                "slot": f"{e['pc']:03d}-{e['lsb']:02d}"})
            if e["map"] == "cla" or "is" not in row:
                row["is"] = e.get("gm2_name") or e["is"]
            row[e["map"]] = "=cla" if e.get("same_as") else e["name"].strip()
        out: dict = {"category": category or None, "map": mk or None}
        if slots:
            out["slots"] = [slots[k] for k in sorted(slots)]
            out["id_format"] = ("instrument_id = <map>-<slot>, e.g. sol-" +
                                out["slots"][0]["slot"] + " ('=cla': identical to "
                                "the Classical tone)")
        if special:
            out["special"] = sorted(special, key=lambda r: r["id"])
        out["maps"] = {k: v["best_for"] for k, v in tonemeta.MAP_INFO.items()}
        return out

    def variants(self, entry: dict) -> dict:
        """The same instrument in the other maps, its LSB variations, and
        related Special tones - the alternatives worth comparing."""
        out: dict = {}
        if entry["kind"] == "drum":
            same_pc = [e for e in self._by_id.values() if e["kind"] == "drum"
                       and e["pc"] == entry["pc"] and e is not entry and not e.get("same_as")]
            if same_pc:
                out["other_maps"] = {e["instrument_id"]: e["name"].strip() for e in same_pc}
            return out
        if entry["map"] in ("sp1", "sp2"):
            twin_id = entry.get("same_sound_as")
            if twin_id:
                twin = self._by_id[twin_id]
                out["same_sound_as"] = {twin_id: twin["name"].strip()}
                out.update(self.variants(twin))
            return out
        siblings = [e for e in self._by_id.values() if e["kind"] == "inst"
                    and e["map"] not in ("sp1", "sp2") and e["pc"] == entry["pc"]]
        other = {e["instrument_id"]: f"{e['name'].strip()} ({e['map_name']})"
                 for e in siblings
                 if e["lsb"] == entry["lsb"] and e is not entry and not e.get("same_as")}
        if other:
            out["other_maps"] = other
        var = {e["instrument_id"]: e["name"].strip() for e in siblings
               if e["map"] == entry["map"] and e["lsb"] != entry["lsb"]}
        if var:
            out["variations"] = var
        twins = {e["instrument_id"]: e["name"].strip() for e in self._by_id.values()
                 if e.get("same_sound_as") == entry["instrument_id"]}
        if twins:
            out["same_sound_as"] = twins
        return out

    # ------------------------------------------------------------- drum keys

    def drum_keys(self, instrument_id: str, q: str = "") -> list[dict]:
        entry = self.get(instrument_id)
        if entry["kind"] != "drum":
            raise ValueError(f"{entry['instrument_id']} is not a drum set")
        ql = (q or "").lower().strip()
        alts = entry.get("keys_alt", {})
        out = []
        for n, name in sorted(entry["keys"].items(), key=lambda kv: int(kv[0])):
            alt = alts.get(n)
            if ql and ql != str(n) and ql not in name.lower() and \
                    (not alt or ql not in alt.lower()):
                continue
            item = {"note": int(n), "name": name.strip()}
            if alt:
                item["alt_name"] = alt
            out.append(item)
        return out

    def resolve_drum_key(self, instrument_id: str, token: str) -> tuple[int, str | None]:
        """Drum name -> key number for one drum set.

        Accepts an alias (kick, snare, chh, ohh, crash, ride, tom1-6, clap ...),
        a key name or part of one ('909 kick 1', 'timpani c'), or a number.
        Returns (note, warning-or-None); raises LookupError when nothing fits.
        """
        entry = self.get(instrument_id)
        keys: dict[int, str] = {int(k): v.strip() for k, v in entry["keys"].items()}
        tok = token.strip()
        if tok.isdigit():
            n = int(tok)
            if not 0 <= n <= 127:
                raise LookupError(f"drum key {n} is out of range 0-127")
            warn = None if n in keys else (
                f"key {n} has no sound in {entry['name'].strip()} "
                f"(keys {min(keys)}-{max(keys)})")
            return n, warn
        ck = _clean_key(tok)
        alias = _DRUM_ALIASES.get(ck)
        if alias:
            pref, pattern = alias
            rx = re.compile(pattern, re.IGNORECASE)
            if pref in keys and rx.search(keys[pref]):
                return pref, None
            for n in sorted(keys):
                if rx.search(keys[n]):
                    return n, None
            if pref in keys:
                return pref, (f"{entry['name'].strip()} has no '{tok}'; key {pref} "
                              f"there is '{keys[pref]}'")
        for n in sorted(keys):  # exact key name
            if _clean_key(keys[n]) == ck:
                return n, None
        partial = [n for n in sorted(keys) if ck and ck in _clean_key(keys[n])]
        if partial:
            return partial[0], None
        words = name_tokens(tok)
        loose = [n for n in sorted(keys)
                 if words and all(any(t.startswith(w) for t in name_tokens(keys[n]))
                                  for w in words)]
        if loose:
            return loose[0], None
        names = ", ".join(f"{n}={keys[n]}" for n in sorted(keys) if 35 <= n <= 59)
        raise LookupError(
            f"no drum key named {token!r} in {entry['instrument_id']} "
            f"{entry['name'].strip()}. Aliases: kick snare rim clap chh phh ohh crash "
            f"ride tom1-tom6 tamb cowbell shaker ... Keys 35-59: {names}")

    def search_waves(self, q: str = "", limit: int = 50) -> list[dict]:
        ql = q.lower()
        hits = [w for w in self.waves if not ql or ql in w["name"].lower()]
        return hits[:max(1, min(limit, 200))]

    # ------------------------------------------------------------- user notes

    def set_note(self, instrument_id: str, rating: int | None = None,
                 note: str | None = None) -> dict:
        """Remember what the listener thought of a tone (persisted on disk).

        rating: 2 favourite, 1 good, 0 neutral, -1 avoid. Ratings feed the
        search ranking. Passing rating=0 and note='' removes the entry.
        """
        entry = self.resolve(instrument_id)
        iid = entry["instrument_id"]
        if rating is not None and rating not in (-1, 0, 1, 2):
            raise ValueError("rating must be 2 (favourite), 1 (good), 0 (neutral) or -1 (avoid)")
        with self._notes_lock:
            cur = dict(self._notes.get(iid, {}))
            if rating is not None:
                cur["rating"] = rating
            if note is not None:
                cur["note"] = note.strip()[:300]
            cur["name"] = entry["name"].strip()
            cur["updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            if not cur.get("rating") and not cur.get("note"):
                self._notes.pop(iid, None)
            else:
                self._notes[iid] = cur
            self.notes_path.parent.mkdir(parents=True, exist_ok=True)
            self.notes_path.write_text(
                json.dumps(self._notes, ensure_ascii=False, indent=1), encoding="utf-8")
        return self.view(entry)

    def rated(self) -> list[dict]:
        out = []
        for iid, n in sorted(self._notes.items(), key=lambda kv: -kv[1].get("rating", 0)):
            e = self._by_id.get(iid)
            if e:
                out.append(self.view(e))
        return out
