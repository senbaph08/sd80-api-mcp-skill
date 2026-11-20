"""The LLM-facing tool layer.

One set of functions, three transports:
  * MCP tools            (mcp_server.py, Streamable HTTP at /mcp)
  * REST                 POST /tools/{name} with the same JSON arguments
  * Claude skill script  .claude/skills/sd80/scripts/sd80.py -> REST

Design rules: few tools, each result small and self-explanatory, every
failure message says how to fix the call, and anything that might not have
reached the instrument carries an explicit warning.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, ValidationError

from . import notation, palettes, tonemeta
from .controller import GROUPS, Sd80Controller, Sd80Error
from .dictionary import MFX_HINT, InstrumentDB
from .midi import MidiBackend
from .song import SongError, SongSpec, SongStore, TrackSpec, compile_song, to_midi_file

SKILL_DIR = Path(__file__).resolve().parent.parent / ".claude" / "skills" / "sd80"
GUIDE_TOPICS = {
    "overview": "SKILL.md",
    "tones": "references/tones.md",
    "notation": "references/notation.md",
    "arranging": "references/arranging.md",
    "troubleshooting": "references/troubleshooting.md",
}

Group = Annotated[Literal["A", "B"], Field(
    description="Part group: A = parts 1-16 (default), B = parts 17-32 on the second port")]
Channel = Annotated[int, Field(ge=1, le=16, description="MIDI channel 1-16 (10 = drums)")]
Level = Annotated[int | None, Field(ge=0, le=127)]


class ToolFailure(Exception):
    """A tool could not do what was asked; the message tells the caller why
    and what to try instead."""


def render(obj: Any) -> str:
    """JSON that is cheap to read: one line per top-level key and per list row."""
    def flat(o: Any) -> str:
        return json.dumps(o, ensure_ascii=False, separators=(", ", ": "))

    if isinstance(obj, str):
        return obj
    if not isinstance(obj, dict):
        return flat(obj)
    lines = []
    for k, v in obj.items():
        if isinstance(v, list) and v and all(isinstance(x, (dict, list)) for x in v):
            lines.append(json.dumps(k) + ": [\n  " + ",\n  ".join(flat(x) for x in v) + "]")
        elif isinstance(v, dict) and v and all(isinstance(x, dict) for x in v.values()):
            rows = ",\n  ".join(f"{json.dumps(kk)}: {flat(vv)}" for kk, vv in v.items())
            lines.append(json.dumps(k) + ": {\n  " + rows + "}")
        else:
            lines.append(f"{json.dumps(k)}: {flat(v)}")
    return "{" + ",\n ".join(lines) + "}"


def _validation_message(e: ValidationError) -> str:
    parts = []
    for err in e.errors()[:6]:
        loc = ".".join(str(x) for x in err["loc"])
        msg = err["msg"]
        if err["type"] == "extra_forbidden":
            msg = "unknown field"
            if "tracks" in err["loc"]:
                msg += " (track fields: " + ", ".join(TrackSpec.model_fields) + ")"
        parts.append(f"{loc}: {msg}")
    more = len(e.errors()) - 6
    return "invalid song: " + "; ".join(parts) + (f"; and {more} more" if more > 0 else "")


class Toolbox:
    """All tools as methods; TOOL_NAMES lists the public ones in display order."""

    TOOL_NAMES = (
        "sd80_status", "sd80_init", "search_instruments", "browse_instruments",
        "get_instrument", "suggest_palette", "audition_instruments", "rate_instrument",
        "set_channel", "set_channel_control", "play_notes", "play_song", "list_songs",
        "get_song", "export_midi", "stop_playback", "list_midi_ports", "open_midi_port",
        "sd80_guide",
    )
    READ_ONLY = {"sd80_status", "search_instruments", "browse_instruments", "get_instrument",
                 "suggest_palette", "list_songs", "get_song", "list_midi_ports", "sd80_guide"}

    def __init__(self, ctl: Sd80Controller, db: InstrumentDB, backend: MidiBackend,
                 store: SongStore) -> None:
        self.ctl = ctl
        self.db = db
        self.backend = backend
        self.store = store

    def call(self, name: str, arguments: dict | None = None) -> Any:
        """Validate ``arguments`` against the tool's signature and run it."""
        from pydantic import validate_call
        if name not in self.TOOL_NAMES:
            raise ToolFailure(f"unknown tool {name!r}; tools: " + ", ".join(self.TOOL_NAMES))
        fn = getattr(self, name)
        try:
            return validate_call(fn)(**(arguments or {}))
        except ValidationError as e:
            raise ToolFailure(_validation_message(e).replace("invalid song", "invalid arguments")
                              ) from None
        except TypeError as e:
            raise ToolFailure(f"bad arguments for {name}: {e}") from None

    @staticmethod
    def _fail(e: Exception) -> ToolFailure:
        if isinstance(e, ValidationError):
            return ToolFailure(_validation_message(e))
        return ToolFailure(str(e))

    # ------------------------------------------------------------ device

    def sd80_status(self) -> dict:
        """Current state of the SD-80: connection, sound-generator mode, what is
        playing (with position and seconds remaining), the tone and mix of every
        channel in use, and the listener's rated tones. Call it first in a
        session and whenever you are unsure what is set up."""
        snap = self.ctl.snapshot()
        rows = []
        for g, chans in snap.pop("channels").items():
            for c, st in chans.items():
                row = {"channel": f"{g}{c}",
                       "tone": (f"{st['instrument_id']} {st['name']}" if st["instrument_id"]
                                else "(not set)"),
                       "volume": st["volume"], "pan": st["pan"], "reverb": st["reverb_send"]}
                if st["chorus_send"]:
                    row["chorus"] = st["chorus_send"]
                if st["kind"] == "drum":
                    row["drums"] = True
                rows.append(row)
        snap["channels_in_use"] = rows
        if not snap["mode"]:
            snap["hint"] = "mode is unknown: call sd80_init once to put the SD-80 in a known state"
        prefs = self.db.rated()
        if prefs:
            snap["rated_tones"] = prefs[:12]
        saved = self.store.list()
        if saved:
            snap["saved_songs"] = [s["song_id"] for s in saved[:12]]
        return snap

    def sd80_init(self, mode: Annotated[Literal["native", "gm2", "gs", "xg"], Field(
            description="Sound generator mode. native = all 1,280 tones including the "
                        "Special sets (recommended)")] = "native") -> dict:
        """Connect to the SD-80 (auto-detects its ports), switch the sound
        generator mode and reset every part to a known state (Piano 1,
        Standard Set on channel 10, default mix). Stops anything playing.
        Needed once per server start - the server already does it at startup,
        so call this only to recover (status shows connected=false or mode=null)
        or to wipe the slate clean."""
        try:
            return self.ctl.init(mode)
        except (Sd80Error, ValueError, RuntimeError) as e:
            raise self._fail(e) from None

    def list_midi_ports(self) -> dict:
        """List the MIDI output ports of the server PC and which ones were
        auto-detected as the SD-80 (group A = USB OUT 1, group B = USB OUT 2).
        Only needed when sd80_init reports that it could not connect."""
        return {
            "ports": [{"index": i, "name": n} for i, n in enumerate(self.backend.list_ports())],
            "sd80_auto_detected": self.backend.detect_sd80(),
            "open": self.backend.port_names,
        }

    def open_midi_port(
        self, group: Group = "A",
        name: Annotated[str | None, Field(description="Exact port name from list_midi_ports")] = None,
        index: Annotated[int | None, Field(ge=0, description="Port index from list_midi_ports")] = None,
    ) -> dict:
        """Open a specific MIDI output port for a part group - for an SD-80 that
        is wired through another MIDI interface. Without name / index the
        auto-detected SD-80 port is opened."""
        try:
            if name is None and index is None:
                name = self.backend.detect_sd80().get(group)
                if not name:
                    raise ToolFailure(
                        "no SD-80 port was auto-detected; pass name or index from "
                        "list_midi_ports (is the SD-80 powered on and connected?)")
            opened = self.backend.open_port(name=name, index=index, group=group)
            return {"opened": opened, "group": group, "open": self.backend.port_names,
                    "next": "call sd80_init to reset the instrument"}
        except (ValueError, RuntimeError) as e:
            raise self._fail(e) from None

    # ------------------------------------------------------------ tones

    def search_instruments(
        self,
        query: Annotated[str, Field(
            description="What you are looking for: instrument, character, style or exact "
                        "tone name - e.g. 'tenor sax', 'warm pad', 'rotary organ', "
                        "'jupiter brass', 'エレピ'. English or Japanese")] = "",
        role: Annotated[Literal["solo", "ensemble", "realistic", "effect"] | None, Field(
            description="How the tone will be used; ranks the best-suited sound set first. "
                        "solo = featured melody (Solo set), ensemble = blends in a mix "
                        "(Classical / Contemporary), realistic = exposed acoustic part "
                        "(Contemporary), effect = MFX hero sound for channels 1-3 "
                        "(Enhanced / Special)")] = None,
        category: Annotated[str | None, Field(
            description="Limit to one family: Piano, Chromatic Percussion, Organ, Guitar, "
                        "Bass, Strings, Ensemble, Brass, Reed, Pipe, Synth Lead, Synth Pad, "
                        "Synth Effects, Ethnic, Percussive, Sound Effects, Drum Kit")] = None,
        map_key: Annotated[str | None, Field(
            description="Limit to one sound set: cla, con, sol, enh, sp1, sp2 "
                        "(drum sets: dcla, dcon, dsol, denh)")] = None,
        kind: Annotated[Literal["any", "inst", "drum", "drum_key"], Field(
            description="inst = instruments, drum = drum sets, drum_key = single drum "
                        "sounds (returns the sets and key numbers that have them)")] = "any",
        limit: Annotated[int, Field(ge=1, le=100)] = 12,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> dict:
        """Find tones among the SD-80's 1,280 instruments and 36 drum sets.
        The search understands what a tone is, not just its name: each result
        has id, name, map (sound set), is (the actual instrument), tags and
        typical range. The same instrument usually exists in four sound sets
        with different character - pass `role` so the right one comes first,
        and prefer results over guessing ids. `mfx: true` tones only sound as
        designed on channels 1-3. Results marked `rating` were judged by the
        listener before."""
        try:
            result = self.db.search(q=query, category=category, map_key=map_key, kind=kind,
                                    limit=limit, offset=offset, role=role)
        except ValueError as e:
            raise self._fail(e) from None
        # a style word that matched no tone ("jazz piano") still points somewhere useful
        for word in query.replace("　", " ").split():
            p = palettes.find(word, exact=True)
            if p is not None and word.lower() not in ("piano", "ピアノ", "koto", "harpsichord"):
                result.setdefault("hints", []).append(
                    f"for a complete {p.title.lower()} line-up see suggest_palette('{p.key}')")
                break
        return result

    def browse_instruments(
        self,
        category: Annotated[str | None, Field(
            description="A family name such as Bass, Brass, Synth Pad or Drum Kit")] = None,
        map_key: Annotated[str | None, Field(
            description="Optional sound set: cla, con, sol, enh, sp1, sp2")] = None,
    ) -> dict:
        """Without arguments: the overview - families with tone counts, what
        each of the six sound sets is for, and the id format. With a category:
        every tone of that family as a table, one row per instrument with its
        name in the Classical / Contemporary / Solo / Enhanced sets side by
        side, plus the Special-set tones. Use it to see all options at once
        instead of running many searches."""
        try:
            return self.db.browse(category, map_key)
        except ValueError as e:
            raise self._fail(e) from None

    def get_instrument(
        self,
        instrument_id: Annotated[str, Field(description="e.g. sol-067-00, or an exact tone name")],
        key_query: Annotated[str | None, Field(
            description="Drum sets only: filter the key table by name or number, "
                        "e.g. 'snare' or '46'")] = None,
    ) -> dict:
        """Everything about one tone: what it is, tags, typical range, a tip for
        writing its part, and its alternatives - the same instrument in the
        other sound sets, its variations and related Special tones. For a drum
        set: the key table (note number -> drum sound)."""
        try:
            entry = self.db.resolve(instrument_id)
        except LookupError as e:
            raise self._fail(e) from None
        out = self.db.view(entry, detail=True)
        info = tonemeta.MAP_INFO.get(entry["map"]) or tonemeta.DRUM_MAP_INFO.get(entry["map"])
        out["sound_set"] = info["character"]
        tip = tonemeta.CATEGORY_TIPS.get(entry["category"])
        if tip:
            out["writing_tip"] = tip
        if entry.get("mfx"):
            out["mfx_note"] = MFX_HINT
        if entry.get("guess"):
            out["guess_note"] = ("the description is inferred from the patch name only; "
                                 "use audition_instruments to hear it")
        alternatives = self.db.variants(entry)
        if alternatives:
            out["alternatives"] = alternatives
        if entry["kind"] == "drum":
            keys = self.db.drum_keys(entry["instrument_id"], key_query or "")
            out["keys"] = {str(k["note"]): k["name"] for k in keys}
            out["key_names"] = ("in notation / drum grids use these numbers or the aliases "
                                "kick snare rim clap chh phh ohh crash ride tom1-tom6 tamb "
                                "cowbell shaker conga bongo ...")
        return out

    def suggest_palette(
        self,
        style: Annotated[str | None, Field(
            description="Style or ensemble, e.g. 'jazz', 'rock', 'orchestra', 'funk', "
                        "'chiptune', '和風'. Omit to list every available style")] = None,
    ) -> dict:
        """A ready-made line-up for a musical style: which tone goes on which
        channel, with volume / pan / reverb values and drop-in alternatives per
        role. A good starting point for play_song - MFX tones are already
        placed on channels 1-3 and drums on 10. The tones were chosen by name
        and sound-set character, so swap them after listening."""
        if not style:
            return {"styles": palettes.styles(),
                    "next": "suggest_palette(style=...) returns the tracks"}
        p = palettes.find(style)
        if p is None:
            raise ToolFailure(f"no palette for {style!r}; available: "
                              + ", ".join(s["style"] for s in palettes.styles())
                              + ". Otherwise build a line-up with search_instruments.")
        return palettes.describe(p, self.db)

    def audition_instruments(
        self,
        instrument_ids: Annotated[list[str], Field(
            min_length=1, max_length=12, description="Tones to compare, in playing order")],
        notes: Annotated[str | None, Field(
            description="Phrase to play on each tone (notation, see play_notes). Default: "
                        "a short demo phrase suited to each tone's family and range")] = None,
        bpm: Annotated[float, Field(ge=20, le=300)] = 100,
        channel: Annotated[int | None, Field(
            ge=1, le=16, description="Channel to audition on. Default 1 (an MFX part, so "
                                     "Enhanced / Special tones are heard with their effect) "
                                     "or 10 for drum sets")] = None,
        group: Group = "A",
    ) -> dict:
        """Play a phrase on several candidate tones one after another so the
        listener can compare them and pick - you cannot hear, they can. Returns
        the playing order with start times; tell the listener the order and ask
        which they prefer, then record the verdict with rate_instrument. Stops
        current playback; the channel's previous tone is restored afterwards."""
        try:
            return self.ctl.audition(instrument_ids, notes=notes, bpm=bpm, channel=channel,
                                     group=group)
        except Sd80Error as e:
            raise self._fail(e) from None

    def rate_instrument(
        self,
        instrument_id: str,
        rating: Annotated[Literal[-1, 0, 1, 2] | None, Field(
            description="2 = favourite, 1 = good, 0 = neutral, -1 = avoid")] = None,
        note: Annotated[str | None, Field(
            description="What the listener said about the tone, in a few words "
                        "(e.g. 'warm, great for ballads', 'too thin')")] = None,
    ) -> dict:
        """Remember the listener's opinion of a tone. Ratings are stored on the
        server, shown in later search results and used for ranking (favourites
        first, 'avoid' last), so tone choices improve from session to session.
        Call it whenever the listener reacts to a tone."""
        try:
            return {"saved": self.db.set_note(instrument_id, rating, note)}
        except (LookupError, ValueError) as e:
            raise self._fail(e) from None

    # ------------------------------------------------------------ channels

    def set_channel(
        self,
        channel: Channel,
        instrument_id: Annotated[str | None, Field(
            description="Tone to select, e.g. sol-001-00; a drum set id (dsol-001-00) "
                        "turns the channel into a drum part")] = None,
        volume: Annotated[Level, Field(description="CC7 level 0-127 (default 100)")] = None,
        pan: Annotated[Level, Field(description="CC10: 0 left, 64 centre, 127 right")] = None,
        reverb: Annotated[Level, Field(description="CC91 reverb send (default 40)")] = None,
        chorus: Annotated[Level, Field(description="CC93 chorus send (default 0)")] = None,
        group: Group = "A",
    ) -> dict:
        """Select the tone and / or set the mix of one channel (any subset of the
        arguments). Bank Select and Program Change are assembled for you from
        the instrument_id. Not needed before play_song, which sets up its own
        tracks. The result carries hints, e.g. when an MFX tone is placed on a
        channel that has no MFX."""
        try:
            return self.ctl.set_channel(group, channel, instrument_id, volume=volume, pan=pan,
                                        reverb=reverb, chorus=chorus)
        except Sd80Error as e:
            raise self._fail(e) from None

    def set_channel_control(
        self,
        channel: Channel,
        controller: Annotated[int, Field(ge=0, le=127, description="Control Change number")],
        value: Annotated[int, Field(ge=0, le=127)],
        group: Group = "A",
    ) -> dict:
        """Send one raw Control Change right now - for sound shaping that
        set_channel does not cover: 1 modulation, 5 portamento time, 65
        portamento on/off, 71 resonance, 72 release, 73 attack, 74 cutoff
        (64 = unchanged for 71-74), 11 expression, 64 sustain pedal, 121 reset
        controllers. Inside a song use notation tokens (cutoff=90, mod=40)."""
        try:
            return self.ctl.control_change(group, channel, controller, value)
        except Sd80Error as e:
            raise self._fail(e) from None

    # ------------------------------------------------------------ playing

    def play_notes(
        self,
        channel: Channel,
        notes: Annotated[str | list[str] | None, Field(
            description="Notation, e.g. 'C4:1 E4:0.5 G4:0.5 | C4+E4+G4:2 R:2'. "
                        "pitch:beats, '+' for chords, R = rest, '|' = bar line, @vel, "
                        "[..]*n repeats; a list = simultaneous voices. On a drum channel "
                        "use drum names: 'kick:1 snare:1'")] = None,
        drums: Annotated[dict[str, str] | None, Field(
            description="Drum grid for a drum channel: {'kick':'x...x...x...x...', "
                        "'snare':'....x.......x...','chh':'x.x.x.x.x.x.x.x.'} - one "
                        "character per 16th note; x hit, X accent, o soft, . rest")] = None,
        bpm: Annotated[float, Field(ge=20, le=300)] = 120,
        instrument_id: Annotated[str | None, Field(
            description="Select this tone on the channel first (optional)")] = None,
        repeat: Annotated[int, Field(ge=1, le=64, description="Times to repeat the phrase")] = 1,
        velocity: Annotated[int, Field(ge=1, le=127, description="Default note velocity")] = 96,
        swing: Annotated[float, Field(ge=0, le=1)] = 0,
        time_signature: str = "4/4",
        step: Annotated[float, Field(gt=0, le=16, description="Beats per grid character")] = 0.25,
        layer: Annotated[bool, Field(
            description="true = play on top of whatever is running; false (default) = "
                        "stop current playback first")] = False,
        group: Group = "A",
    ) -> dict:
        """Play a phrase on one channel right away - for trying a tone, a riff or
        a drum pattern. Returns immediately with duration_s; the phrase keeps
        playing in the background. Bar lengths and pitches are checked and
        problems come back as warnings. For anything with several instruments
        use play_song."""
        if not notes and not drums:
            raise ToolFailure("give notes (e.g. 'C4:1 E4:1 G4:2') and / or a drums grid")
        try:
            spec = SongSpec(
                name="phrase", bpm=bpm, time_signature=time_signature, swing=swing,
                tracks=[TrackSpec(name="phrase", channel=channel, group=group,
                                  instrument_id=instrument_id, notes=notes or None,
                                  drums=drums or None, step=step, velocity=velocity,
                                  repeat=repeat)])
            compiled = compile_song(spec, self.db, self.ctl.channel_state)
            out = self.ctl.play_compiled(compiled, kind="phrase", replace=not layer)
        except (SongError, Sd80Error, ValidationError, notation.NotationError) as e:
            raise self._fail(e) from None
        row = compiled.summary["tracks"][0]
        st = self.ctl.channel_state(group, channel)
        out["channel"] = f"{group}{channel}"
        out["tone"] = f"{st['instrument_id']} {st['name']}" if st.get("instrument_id") else None
        out["notes"] = row["notes"]
        for k in ("range", "keys"):
            if k in row:
                out[k] = row[k]
        out.pop("events", None)
        if compiled.warnings:
            out["warnings"] = compiled.warnings
        return out

    def play_song(
        self,
        song: Annotated[SongSpec | None, Field(
            description="A new or revised song. It is validated, saved under its name "
                        "and played")] = None,
        song_id: Annotated[str | None, Field(
            description="Replay a saved song instead of sending one (see list_songs)")] = None,
        start_bar: Annotated[int, Field(ge=1, description="Bar to start from")] = 1,
        loops: Annotated[int, Field(ge=1, le=64, description="Times to play it through")] = 1,
        dry_run: Annotated[bool, Field(
            description="true = only validate and report bars, ranges and warnings; "
                        "play and save nothing")] = False,
        instruments: Annotated[dict[str, str] | None, Field(
            description="With song_id: swap tones without resending the song - "
                        "{track name: instrument_id}, e.g. {'piano': 'con-001-00'}. "
                        "The change is saved")] = None,
        bpm: Annotated[float | None, Field(
            ge=20, le=300, description="With song_id: new tempo (saved)")] = None,
    ) -> dict:
        """Play a multi-track song. Give `tracks` (channel + instrument_id + mix)
        and the music either as flat `notes` / `drums` per track, or as named
        `sections` whose parts loop to fill the section, ordered by
        `arrangement` - e.g. a 1-bar drum grid and a 2-bar bass riff under an
        8-bar melody. Tones and mix are sent first, then the song starts
        (replacing current playback) and the call returns at once with
        duration_s and a summary (bars, per-track note count and range) plus
        warnings: miscounted bars, notes outside an instrument's range, MFX
        tones on channels without MFX. Fix warnings and send again. The song
        is saved; iterate cheaply with song_id + instruments / bpm / start_bar.
        Example song: {"name":"demo","bpm":110,"tracks":[
        {"name":"piano","channel":1,"instrument_id":"sol-001-00"},
        {"name":"bass","channel":2,"instrument_id":"sol-033-00"},
        {"name":"drums","channel":10,"instrument_id":"dsol-001-00"}],
        "sections":{"A":{"bars":4,"parts":{
        "piano":"C4+E4+G4:2 F4+A4+C5:2 | G3+B3+D4:2 C4+E4+G4:2",
        "bass":"C2:2 F2:2 | G2:2 C2:2",
        "drums":{"kick":"x.......x.x.....","snare":"....x.......x...",
        "chh":"x.x.x.x.x.x.x.x."}}}},"arrangement":["A","A"]}"""
        if (song is None) == (song_id is None):
            raise ToolFailure("pass either song (a new / revised song) or song_id "
                              "(replay a saved one)")
        try:
            changed = False
            if song is None:
                spec = self.store.load(song_id)
                if instruments:
                    names = {(t.name or f"ch{t.channel}").lower(): t for t in spec.tracks}
                    for track_name, iid in instruments.items():
                        t = names.get(track_name.lower())
                        if t is None:
                            raise ToolFailure(f"song has no track {track_name!r}; tracks: "
                                              + ", ".join(names))
                        t.instrument_id = self.db.resolve(iid)["instrument_id"]
                    changed = True
                if bpm is not None:
                    spec.bpm = bpm
                    changed = True
            else:
                spec = song
                if instruments or bpm is not None:
                    raise ToolFailure("instruments / bpm overrides go with song_id; when "
                                      "sending a song, put them in the song itself")
            compiled = compile_song(spec, self.db, self.ctl.channel_state)
            out: dict = {}
            if dry_run:
                out["dry_run"] = True
            else:
                sid = self.store.save(spec) if (song is not None or changed) else song_id
                out["song_id"] = sid
                out.update(self.ctl.play_compiled(compiled, kind="song", song_id=sid,
                                                  start_bar=start_bar, loops=loops))
                out.pop("events", None)
        except (SongError, Sd80Error, LookupError, ValidationError,
                notation.NotationError) as e:
            raise self._fail(e) from None
        out["summary"] = compiled.summary
        if compiled.warnings:
            out["warnings"] = compiled.warnings
        elif dry_run:
            out["ok"] = "no problems found"
        return out

    def list_songs(self) -> dict:
        """Songs saved on the server (most recent first) - replay one with
        play_song(song_id=...), fetch it for editing with get_song."""
        return {"songs": self.store.list(), "playing": self.ctl.transport()}

    def get_song(self, song_id: str) -> dict:
        """The full definition of a saved song, ready to edit and send back
        through play_song(song=...)."""
        try:
            return self.store.load(song_id).model_dump(exclude_none=True, exclude_defaults=True)
        except SongError as e:
            raise self._fail(e) from None

    def export_midi(self, song_id: str) -> dict:
        """Write a saved song as a Standard MIDI File (.mid, one track per song
        track, with the SD-80 bank selects) next to the saved song on the
        server, for use in a DAW. Returns the file path."""
        try:
            spec = self.store.load(song_id)
            compiled = compile_song(spec, self.db)
            self.store.dir.mkdir(parents=True, exist_ok=True)
            sid = song_id if (self.store.dir / f"{song_id}.json").exists() \
                else self.store.save(spec)
            path = self.store.midi_path(sid)
            path.write_bytes(to_midi_file(compiled))
        except (SongError, OSError) as e:
            raise self._fail(e) from None
        return {"song_id": sid, "path": str(path), "bytes": path.stat().st_size,
                "bars": compiled.summary["bars"]}

    def stop_playback(self) -> dict:
        """Stop everything immediately: cancels scheduled notes and silences
        all channels (also the way out of a stuck note)."""
        return self.ctl.stop()

    # ------------------------------------------------------------ guide

    def sd80_guide(
        self,
        topic: Annotated[Literal["overview", "tones", "notation", "arranging",
                                 "troubleshooting"], Field(
            description="overview = workflow; tones = choosing sounds and the six sound "
                        "sets; notation = full note / drum / controller syntax; arranging "
                        "= writing parts that sound good; troubleshooting = no sound etc.")
        ] = "overview",
    ) -> str:
        """The user manual for this server. Read `overview` once at the start
        if you have not used these tools before, and the other topics when you
        need detail (the same text ships as the `sd80` Claude skill)."""
        path = SKILL_DIR / GUIDE_TOPICS[topic]
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            raise ToolFailure(f"guide file missing: {path}") from None
        if text.startswith("---"):            # strip the skill front matter
            end = text.find("\n---", 3)
            if end != -1:
                text = text[end + 4:].lstrip()
        return text


def group_ok(value: str) -> str:
    g = str(value).upper()
    if g not in GROUPS:
        raise Sd80Error("group must be A or B")
    return g
