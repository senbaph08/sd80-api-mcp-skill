"""Song model: what an LLM writes (SongSpec) -> timed MIDI events.

A song is a list of tracks (channel + tone + mix) and either
  * flat content per track (``notes`` / ``drums``), or
  * named ``sections`` holding one part per track, played in ``arrangement``
    order - parts loop to fill their section, like clips in a DAW.
Both can be combined: flat content plays from bar 1 on top of the sections.

compile_song() validates everything up front and returns warnings (miscounted
bars, notes outside an instrument's range, MFX tones on the wrong channel)
so mistakes are reported before anything sounds.
"""

from __future__ import annotations

import json
import math
import random
import re
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import notation
from .dictionary import InstrumentDB
from .tonemeta import note_name, range_text

SONG_DIR = Path(__file__).resolve().parent.parent / "data" / "songs"

PRIO_OFF, PRIO_CTRL, PRIO_ON = 0, 1, 2
DEFAULT_DRUM_SET = "dcla-001-00"
MFX_CHANNELS = (1, 2, 3)   # group A parts routed to MFX with factory settings


class SongError(ValueError):
    """A problem in a song definition, phrased so the author can fix it."""


# ---------------------------------------------------------------- models

class NoteEvent(BaseModel):
    """One note with explicit timing (the long form of the notation)."""
    model_config = ConfigDict(extra="forbid")
    note: int | str = Field(..., description="MIDI number 0-127 or a name: C4, F#3, kick")
    start_beats: float = Field(0, ge=0)
    dur_beats: float = Field(1, gt=0)
    velocity: int = Field(100, ge=1, le=127)


class TrackSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(
        None, description="Label used as the key in sections[].parts (default 'ch<channel>')")
    channel: int = Field(..., ge=1, le=16, description="MIDI channel 1-16; 10 is the drum channel")
    group: Literal["A", "B"] = Field("A", description="Part group: A = parts 1-16, B = parts 17-32")
    instrument_id: str | None = Field(
        None, description="Tone for this track, e.g. sol-001-00 or dsol-001-00 "
                          "(from search_instruments / suggest_palette). Omit to keep the "
                          "channel's current tone")
    volume: int | None = Field(None, ge=0, le=127, description="CC7, default 100")
    pan: int | None = Field(None, ge=0, le=127, description="CC10, 0 left - 64 centre - 127 right")
    reverb: int | None = Field(None, ge=0, le=127, description="CC91 reverb send, default 40")
    chorus: int | None = Field(None, ge=0, le=127, description="CC93 chorus send, default 0")
    velocity: int = Field(96, ge=1, le=127, description="Velocity for notes written without @")
    transpose: int = Field(0, ge=-48, le=48, description="Semitones added to every pitch")
    gate: float = Field(1.0, ge=0.05, le=1.0,
                        description="Fraction of each note's length that sounds (0.5 = staccato)")
    bend_range: int | None = Field(None, ge=1, le=24,
                                   description="Pitch-bend range in semitones for bend= (default 2)")
    notes: str | list[str] | list[NoteEvent] | None = Field(
        None, description="Flat content from bar 1: notation string such as "
                          "'C4:1 E4:1 G4:2 | R:4', a list of such strings (simultaneous "
                          "voices), or explicit note events. Omit when using sections")
    drums: dict[str, str] | None = Field(
        None, description="Flat drum grid from bar 1, e.g. {'kick':'x...x...x...x...', "
                          "'snare':'....x.......x...'} (drum tracks only)")
    step: float = Field(0.25, gt=0, le=16, description="Beats per grid character (0.25 = 16th)")
    repeat: int = Field(1, ge=1, le=256, description="Times the flat content is repeated")


class SectionSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bars: int | None = Field(
        None, ge=1, le=256, description="Length in bars (default: the longest part)")
    parts: dict[str, str | list[str] | dict[str, Any]] = Field(
        ..., description="track name -> content for this section: a notation string, a list "
                         "of strings (voices), or a drum grid {'kick': 'x...', ...}. A part "
                         "shorter than the section loops to fill it; use "
                         "{'notes': '...', 'loop': false} to play it once")


class SongSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field("untitled", max_length=80)
    bpm: float = Field(120, ge=20, le=300, description="Quarter notes per minute")
    time_signature: str = Field("4/4", description="e.g. 4/4, 3/4, 6/8 (beats are quarter notes)")
    swing: float = Field(0, ge=0, le=1,
                         description="0 straight ... 1 full triplet swing of the off-beat 8ths")
    humanize: float = Field(0, ge=0, le=1,
                            description="Random velocity / timing variation, 0 none ... 1 loose")
    tracks: list[TrackSpec] = Field(..., min_length=1, max_length=32)
    sections: dict[str, SectionSpec] | None = Field(
        None, description="Named sections (intro, verse, chorus ...)")
    arrangement: list[str] | None = Field(
        None, description="Order in which sections are played, e.g. ['intro','verse',"
                          "'chorus','verse','chorus']. Default: each section once")


# ---------------------------------------------------------------- compile

@dataclass
class Event:
    beat: float
    prio: int
    group: str
    msg: list[int]
    track: int


@dataclass
class Compiled:
    spec: SongSpec
    bpm: float
    beats_per_bar: float
    total_beats: float
    events: list[Event]
    setup: list[tuple[str, list[int], int]]          # (group, message, track index)
    channels: list[dict]                             # state updates per track
    summary: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def duration_s(self) -> float:
        return self.total_beats * 60.0 / self.bpm


def beats_per_bar(time_signature: str) -> float:
    m = re.fullmatch(r"\s*(\d{1,2})\s*/\s*(\d{1,2})\s*", time_signature or "")
    if not m or int(m.group(2)) not in (1, 2, 4, 8, 16) or not 1 <= int(m.group(1)) <= 32:
        raise SongError(f"bad time_signature {time_signature!r}: use forms like 4/4, 3/4, 6/8")
    return int(m.group(1)) * 4.0 / int(m.group(2))


def _swing_warp(beat: float, swing: float) -> float:
    if not swing:
        return beat
    whole = math.floor(beat)
    f = beat - whole
    d = swing / 6.0  # off-beat 8th moves from .5 towards .667
    f = f * (0.5 + d) / 0.5 if f < 0.5 else 0.5 + d + (f - 0.5) * (0.5 - d) / 0.5
    return whole + f


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not s or re.search(r"[^\x00-\x7f]", name):
        s = (s + "-" if s else "song-") + f"{zlib.crc32(name.encode('utf-8')) & 0xFFFFFF:06x}"
    return s[:60]


ChannelState = Callable[[str, int], dict]


class _TrackCtx:
    def __init__(self, index: int, spec: TrackSpec, entry: dict | None, drum_set: str | None,
                 db: InstrumentDB) -> None:
        self.index = index
        self.spec = spec
        self.entry = entry
        self.drum_set = drum_set
        self.db = db
        self.key = spec.name or (f"ch{spec.channel}" if spec.group == "A"
                                 else f"B{spec.channel}")
        self.notes: list[notation.Note] = []       # absolute beats
        self.controls: list[notation.Control] = []

    @property
    def label(self) -> str:
        return f"track '{self.key}'"

    def resolver(self):
        if not self.drum_set:
            return None
        return lambda name: self.db.resolve_drum_key(self.drum_set, name)

    def parse(self, content: Any, bpb: float, where: str, step: float | None = None
              ) -> tuple[notation.Parsed, bool]:
        """-> (parsed part, loop flag)."""
        spec = self.spec
        loop = True
        step = step or spec.step
        label = f"{where} {self.label}".strip()
        common = dict(beats_per_bar=bpb, default_velocity=spec.velocity,
                      transpose=0 if self.drum_set else spec.transpose,
                      bend_range=float(spec.bend_range or 2),
                      resolve_drum=self.resolver(), label=label)
        try:
            if isinstance(content, dict):
                content = dict(content)
                try:  # options may sit next to grid rows or next to notes / drums
                    loop = bool(content.pop("loop", True))
                    step = float(content.pop("step", step))
                except (TypeError, ValueError):
                    raise SongError(f"{label}: 'step' must be a number of beats") from None
                if set(content) & {"notes", "drums", "grid", "events"}:
                    unknown = set(content) - {"notes", "drums", "grid", "events"}
                    if unknown:
                        raise SongError(
                            f"{label}: unexpected keys {sorted(unknown)} next to notes / "
                            "drums - a part is either a drum grid {'kick': 'x...'} or "
                            "{'notes': ..., 'drums': ..., 'loop': ..., 'step': ...}")
                    merged = notation.Parsed()
                    for k in ("notes", "drums", "grid", "events"):
                        if content.get(k) is not None:
                            sub, _ = self.parse(content[k], bpb, where, step)
                            _merge(merged, sub)
                    return merged, loop
                if not self.drum_set:
                    raise SongError(
                        f"{label}: a drum grid needs a drum track - give the track a "
                        "drum set (instrument_id d...-...) or use channel 10")
                return notation.parse_grid({str(k): v for k, v in content.items()},
                                           step=step, resolve_drum=self.resolver(),
                                           label=label), loop
            if isinstance(content, str):
                return notation.parse_notes(content, **common), loop
            if isinstance(content, list):
                merged = notation.Parsed()
                explicit = [c for c in content if not isinstance(c, str)]
                for voice in (c for c in content if isinstance(c, str)):
                    _merge(merged, notation.parse_notes(voice, **common))
                for ev in explicit:
                    ev = ev if isinstance(ev, NoteEvent) else NoteEvent.model_validate(ev)
                    n = ev.note if isinstance(ev.note, int) else notation.note_number(ev.note)
                    if n is None and self.drum_set:
                        n, warn = self.db.resolve_drum_key(self.drum_set, str(ev.note))
                        if warn:
                            merged.warnings.append(f"{label}: {warn}")
                    if n is not None and not self.drum_set:
                        n += spec.transpose
                    if n is None or not 0 <= n <= 127:
                        raise SongError(f"{label}: cannot read note {ev.note!r}")
                    merged.notes.append(notation.Note(ev.start_beats, ev.dur_beats, n,
                                                      ev.velocity))
                    merged.length = max(merged.length, ev.start_beats + ev.dur_beats)
                return merged, loop
        except notation.NotationError as e:
            raise SongError(str(e)) from None
        except LookupError as e:
            raise SongError(f"{label}: {e}") from None
        raise SongError(f"{label}: content must be a notation string, a list or a drum grid")

    def add(self, part: notation.Parsed, offset: float, limit: float | None = None) -> None:
        for n in part.notes:
            if limit is not None and n.start >= limit - 1e-9:
                continue
            self.notes.append(notation.Note(offset + n.start, n.dur, n.note, n.vel))
        for c in part.controls:
            if limit is not None and c.start >= limit - 1e-9:
                continue
            self.controls.append(notation.Control(offset + c.start, c.kind, c.number, c.value))


def _merge(into: notation.Parsed, part: notation.Parsed) -> None:
    into.notes.extend(part.notes)
    into.controls.extend(part.controls)
    into.warnings.extend(part.warnings)
    into.length = max(into.length, part.length)
    into.bars_marked = into.bars_marked or part.bars_marked


def compile_song(spec: SongSpec, db: InstrumentDB,
                 channel_state: ChannelState | None = None) -> Compiled:
    bpb = beats_per_bar(spec.time_signature)
    warnings: list[str] = []

    # ---- tracks
    tracks: list[_TrackCtx] = []
    for i, t in enumerate(spec.tracks):
        entry = None
        if t.instrument_id:
            try:
                entry = db.resolve(t.instrument_id)
            except LookupError as e:
                raise SongError(f"track {i + 1}: {e}") from None
        state = channel_state(t.group, t.channel) if channel_state else {}
        if entry is not None:
            drum_set = entry["instrument_id"] if entry["kind"] == "drum" else None
        elif state.get("kind") == "drum" or (not state and t.channel == 10):
            drum_set = state.get("instrument_id") or DEFAULT_DRUM_SET
        else:
            drum_set = None
        tracks.append(_TrackCtx(i, t, entry, drum_set, db))
    by_key: dict[str, _TrackCtx] = {}
    for tr in tracks:
        k = tr.key.lower()
        if k in by_key:
            raise SongError(f"two tracks are both named {tr.key!r}: give each track a "
                            "unique 'name'")
        by_key[k] = tr
    by_channel: dict[str, _TrackCtx] = {}
    for tr in tracks:
        for alias in (f"ch{tr.spec.channel}", str(tr.spec.channel)) if tr.spec.group == "A" \
                else (f"b{tr.spec.channel}",):
            by_channel.setdefault(alias, tr)

    def find_track(key: str, where: str) -> _TrackCtx:
        tr = by_key.get(key.lower()) or by_channel.get(key.lower())
        if tr is None:
            raise SongError(f"{where}: no track named {key!r}; tracks are: "
                            + ", ".join(t.key for t in tracks))
        return tr

    # ---- flat content
    total = 0.0
    for tr in tracks:
        t = tr.spec
        for content in (t.notes, t.drums):
            if content is None or content == "" or content == {} or content == []:
                continue
            part, _ = tr.parse(content, bpb, "")
            warnings.extend(part.warnings)
            for r in range(t.repeat):
                tr.add(part, r * part.length)
            total = max(total, t.repeat * part.length)

    # ---- sections
    section_table = []
    if spec.sections:
        order = spec.arrangement or list(spec.sections)
        cache: dict[str, tuple[float, list[tuple[_TrackCtx, notation.Parsed, bool]]]] = {}
        cursor = 0.0
        for sec_name in order:
            if sec_name not in spec.sections:
                raise SongError(f"arrangement names section {sec_name!r} which is not "
                                "defined; sections are: " + ", ".join(spec.sections))
            if sec_name not in cache:
                sec = spec.sections[sec_name]
                parts = []
                longest = 0.0
                for key, content in sec.parts.items():
                    where = f"section '{sec_name}'"
                    tr = find_track(key, where)
                    part, loop = tr.parse(content, bpb, where)
                    warnings.extend(part.warnings)
                    parts.append((tr, part, loop))
                    longest = max(longest, part.length)
                bars = sec.bars or max(1, math.ceil(longest / bpb - 1e-9))
                length = bars * bpb
                for tr, part, _ in parts:
                    if part.length > length + 1e-6:
                        warnings.append(
                            f"section '{sec_name}' {tr.label}: part is "
                            f"{part.length / bpb:g} bars but the section has {bars} - cut off")
                cache[sec_name] = (length, parts)
            length, parts = cache[sec_name]
            for tr, part, loop in parts:
                if part.length <= 0:
                    continue
                reps = max(1, math.ceil(length / part.length - 1e-9)) if loop else 1
                for r in range(reps):
                    off = r * part.length
                    # limit: nothing may start beyond the end of the section
                    tr.add(part, cursor + off, limit=length - off)
            section_table.append({"section": sec_name, "from_bar": int(round(cursor / bpb)) + 1,
                                  "bars": int(round(length / bpb))})
            cursor += length
        total = max(total, cursor)
    elif spec.arrangement:
        raise SongError("arrangement given without sections")

    if not any(tr.notes for tr in tracks):
        raise SongError("the song has no notes: give tracks 'notes' / 'drums', or define "
                        "'sections' with parts")
    total = max(total, max((n.start + n.dur for tr in tracks for n in tr.notes), default=0.0))
    total_bars = max(1, math.ceil(total / bpb - 1e-9))

    # ---- events
    rng = random.Random(zlib.crc32(spec.name.encode("utf-8")))
    h = spec.humanize
    events: list[Event] = []
    setup: list[tuple[str, list[int], int]] = []
    channel_updates: list[dict] = []
    track_rows = []
    seen_channels: dict[tuple[str, int], _TrackCtx] = {}
    mfx_tracks = []
    for tr in tracks:
        t = tr.spec
        ch = t.channel - 1
        g = t.group
        first_on_channel = (g, t.channel) not in seen_channels
        other = seen_channels.setdefault((g, t.channel), tr)
        if other is not tr and tr.entry is not None and other.entry is not None \
                and other.entry is not tr.entry:
            warnings.append(
                f"{tr.label} and {other.label} share channel {g}{t.channel} with different "
                "tones - a channel plays one tone at a time; the later track wins")
        if first_on_channel:
            setup.append((g, [0xB0 | ch, 121, 0], tr.index))       # reset controllers
        update: dict = {"group": g, "channel": t.channel, "expression": 127, "sustain": False}
        if tr.entry is not None:
            e = tr.entry
            setup += [(g, [0xB0 | ch, 0, e["bank_msb"]], tr.index),
                      (g, [0xB0 | ch, 32, e["bank_lsb"]], tr.index),
                      (g, [0xC0 | ch, e["program"]], tr.index)]
            update.update(kind=e["kind"], instrument_id=e["instrument_id"],
                          name=e["name"].strip())
            if e.get("mfx"):
                mfx_tracks.append(tr)
                if g != "A" or t.channel not in MFX_CHANNELS:
                    alt = next((f"{iid} {nm}" for iid, nm in
                                db.variants(e).get("other_maps", {}).items()
                                if iid.startswith(("sol", "con"))), None)
                    warnings.append(
                        f"{tr.label}: {e['instrument_id']} {e['name'].strip()} is an MFX tone "
                        f"but channel {g}{t.channel} is not an MFX part (factory: A1-A3) - it "
                        "will sound dry" + (f"; move it to channel 1-3 or use {alt}" if alt
                                            else "; move it to channel 1-3"))
        for key, cc, state_key in (("volume", 7, "volume"), ("pan", 10, "pan"),
                                   ("reverb", 91, "reverb_send"), ("chorus", 93, "chorus_send")):
            value = getattr(t, key)
            if value is not None:
                setup.append((g, [0xB0 | ch, cc, value], tr.index))
                update[state_key] = value
        if t.bend_range is not None:
            setup += [(g, [0xB0 | ch, 101, 0], tr.index), (g, [0xB0 | ch, 100, 0], tr.index),
                      (g, [0xB0 | ch, 6, t.bend_range], tr.index),
                      (g, [0xB0 | ch, 101, 127], tr.index), (g, [0xB0 | ch, 100, 127], tr.index)]
        channel_updates.append(update)

        gate = 1.0 if tr.drum_set else t.gate
        lo = hi = None
        for n in tr.notes:
            start, vel = n.start, n.vel
            if h:
                start = max(0.0, start + rng.uniform(-0.02, 0.02) * h)
                vel = max(1, min(127, vel + rng.randint(-round(10 * h), round(10 * h))))
            on = _swing_warp(start, spec.swing)
            off = _swing_warp(n.start + n.dur, spec.swing)
            off = on + max(0.02, (off - on) * gate)
            events.append(Event(on, PRIO_ON, g, [0x90 | ch, n.note, vel], tr.index))
            events.append(Event(off, PRIO_OFF, g, [0x80 | ch, n.note, 0], tr.index))
            lo = n.note if lo is None else min(lo, n.note)
            hi = n.note if hi is None else max(hi, n.note)
        for c in tr.controls:
            beat = _swing_warp(c.start, spec.swing)
            if c.kind == "bend":
                msg = [0xE0 | ch, c.value & 0x7F, (c.value >> 7) & 0x7F]
            else:
                msg = [0xB0 | ch, c.number, c.value]
            events.append(Event(beat, PRIO_CTRL, g, msg, tr.index))

        row = {"track": tr.key, "channel": f"{g}{t.channel}", "notes": len(tr.notes)}
        if tr.entry is not None:
            row["tone"] = f"{tr.entry['instrument_id']} {tr.entry['name'].strip()}"
        elif tr.drum_set:
            row["tone"] = f"(current drum set, keys of {tr.drum_set})"
        if lo is not None:
            if tr.drum_set:
                row["keys"] = sorted({n.note for n in tr.notes})
            else:
                row["range"] = f"{note_name(lo)}-{note_name(hi)}"
                rng_ok = tr.entry.get("range") if tr.entry else None
                if rng_ok:
                    outside = [n.note for n in tr.notes
                               if n.note < rng_ok[0] - 2 or n.note > rng_ok[1] + 2]
                    if outside:
                        warnings.append(
                            f"{tr.label}: {len(outside)} of {len(tr.notes)} notes lie outside "
                            f"the typical range of {tr.entry['name'].strip()} "
                            f"({range_text(rng_ok)}); written {note_name(lo)}-{note_name(hi)}")
        else:
            warnings.append(f"{tr.label} has no notes")
        track_rows.append(row)
    if len(mfx_tracks) > 3:
        warnings.append(f"{len(mfx_tracks)} tracks use MFX tones; the SD-80 has three MFX "
                        "units - keep at most three (channels 1-3)")

    events.sort(key=lambda ev: (ev.beat, ev.prio))
    seen: set[str] = set()
    unique_warnings = [w for w in warnings if not (w in seen or seen.add(w))]
    summary = {
        "name": spec.name, "bpm": spec.bpm, "time_signature": spec.time_signature,
        "bars": total_bars, "duration_s": round(total_bars * bpb * 60.0 / spec.bpm, 1),
        "tracks": track_rows,
    }
    if section_table:
        summary["sections"] = section_table
    return Compiled(spec=spec, bpm=spec.bpm, beats_per_bar=bpb, total_beats=total_bars * bpb,
                    events=events, setup=setup, channels=channel_updates, summary=summary,
                    warnings=unique_warnings)


# ---------------------------------------------------------------- Standard MIDI File

def _vlq(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def to_midi_file(compiled: Compiled, ppq: int = 480) -> bytes:
    """Format-1 Standard MIDI File of a compiled song (one MIDI track per song
    track; group B tracks carry a port meta event)."""
    spec = compiled.spec
    num, den = (int(x) for x in spec.time_signature.replace(" ", "").split("/"))
    tempo = round(60_000_000 / spec.bpm)
    conductor = (b"\x00\xff\x03" + _vlq(len(spec.name.encode("utf-8"))) + spec.name.encode("utf-8")
                 + b"\x00\xff\x51\x03" + tempo.to_bytes(3, "big")
                 + b"\x00\xff\x58\x04" + bytes([num, int(math.log2(den)), 24, 8])
                 + b"\x00\xff\x2f\x00")
    chunks = [conductor]
    for i, t in enumerate(spec.tracks):
        label = (t.name or f"ch{t.channel}").encode("utf-8")
        data = bytearray(b"\x00\xff\x03" + _vlq(len(label)) + label)
        if t.group == "B":
            data += b"\x00\xff\x21\x01\x01"
        timeline = [(0, PRIO_CTRL, msg) for _, msg, idx in compiled.setup if idx == i]
        timeline += [(round(ev.beat * ppq), ev.prio + 1, ev.msg)
                     for ev in compiled.events if ev.track == i]
        timeline.sort(key=lambda x: (x[0], x[1]))
        last = 0
        for tick, _, msg in timeline:
            data += _vlq(tick - last) + bytes(msg)
            last = tick
        data += b"\x00\xff\x2f\x00"
        chunks.append(bytes(data))
    out = bytearray(b"MThd" + struct.pack(">IHHH", 6, 1, len(chunks), ppq))
    for c in chunks:
        out += b"MTrk" + struct.pack(">I", len(c)) + c
    return bytes(out)


# ---------------------------------------------------------------- store

class SongStore:
    """Songs kept on disk (data/songs/*.json) so they survive restarts and
    can be replayed, edited and exported in later sessions."""

    def __init__(self, directory: Path | None = None) -> None:
        self.dir = directory or SONG_DIR

    def save(self, spec: SongSpec) -> str:
        sid = _slug(spec.name)
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"{sid}.json").write_text(
            json.dumps(spec.model_dump(exclude_none=True), ensure_ascii=False, indent=1),
            encoding="utf-8")
        return sid

    def load(self, song_id: str) -> SongSpec:
        sid = (song_id or "").strip()
        path = self.dir / f"{sid}.json"
        if not re.fullmatch(r"[a-z0-9\-]{1,80}", sid) or not path.exists():
            alt = self.dir / f"{_slug(sid)}.json"   # allow the song name as well
            if alt.exists():
                path = alt
            else:
                known = ", ".join(s["song_id"] for s in self.list()) or "none saved yet"
                raise SongError(f"unknown song {song_id!r}; saved songs: {known}")
        return SongSpec.model_validate(json.loads(path.read_text(encoding="utf-8")))

    def list(self) -> list[dict]:
        out = []
        if not self.dir.exists():
            return out
        for p in sorted(self.dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            out.append({"song_id": p.stem, "name": raw.get("name"), "bpm": raw.get("bpm"),
                        "tracks": len(raw.get("tracks", [])),
                        "sections": list((raw.get("sections") or {}).keys())})
        return out

    def delete(self, song_id: str) -> None:
        self.load(song_id)
        for ext in (".json", ".mid"):
            p = self.dir / f"{song_id}{ext}"
            if p.exists():
                p.unlink()

    def midi_path(self, song_id: str) -> Path:
        return self.dir / f"{song_id}.mid"
