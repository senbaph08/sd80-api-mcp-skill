"""High-level SD-80 control: tone selection, channel state, playback scheduler.

Tone selection follows the SD-80 Owner's Manual (Native mode):
    CC0 (bank MSB) -> CC32 (LSB = variation) -> Program Change.
Bank MSB also switches the Part Mode automatically:
    80/81/87/96-99 -> Inst part, 104-107/86 -> Drum part.

Multi-effects (manual p.17, p.53): in Native mode an Enhanced / Special tone
does not bring its effect along - the part must be routed to one of the three
MFX units. With factory settings that is the case for parts A01-A03 only, so
the controller hints whenever such a tone lands elsewhere.
"""

from __future__ import annotations

import heapq
import itertools
import sys
import threading
import time

from . import notation, sysex
from .dictionary import InstrumentDB, normalize_instrument_id  # noqa: F401  (re-export)
from .midi import MidiBackend
from .song import (MFX_CHANNELS, PRIO_CTRL, PRIO_OFF, PRIO_ON, Compiled, Event)

GROUPS = ("A", "B")
DEFAULT_VOLUME = 100
DEFAULT_PAN = 64
DEFAULT_REVERB = 40
DEFAULT_INSTRUMENT = "cla-001-00"
DEFAULT_DRUM_SET = "dcla-001-00"
LEAD_IN_S = 0.25          # gap between tone setup and the first note
_MIX_CC = {"volume": 7, "pan": 10, "expression": 11, "reverb": 91, "chorus": 93}
_STATE_KEY = {7: "volume", 10: "pan", 11: "expression", 91: "reverb_send", 93: "chorus_send"}

_DEMO_PHRASES = {
    "keys": "C4:0.5 E4:0.5 G4:0.5 C5:0.5 B4:0.5 G4:0.5 E4:0.5 G4:0.5 | C3+G3+E4+G4+C5:3",
    "chords": "C3+G3+E4+C5:2 F3+A3+F4+C5:2 | G3+B3+D4+G4:2 C3+G3+E4+C5:2",
    "bass": "C2:1 C2:0.5 G2:0.5 A2:1 G2:0.5 E2:0.5 | F2:1 F2:0.5 G2:0.5 C2:2",
    "line": "E4:1 G4:0.5 A4:0.5 G4:1 E4:1 | D4:0.5 E4:0.5 F4:1 E4:2",
    "hits": "C4:0.5 C4:0.5 G4:0.5 C4:0.5 E4:1 C4:1",
    "sfx": "C4:3",
}
_DEMO_FOR_CATEGORY = {
    "Piano": "keys", "Chromatic Percussion": "keys", "Guitar": "keys", "Ethnic": "keys",
    "Organ": "chords", "Ensemble": "chords", "Synth Pad": "chords", "Synth Effects": "chords",
    "Bass": "bass", "Strings": "line", "Brass": "line", "Reed": "line", "Pipe": "line",
    "Synth Lead": "line", "Percussive": "hits", "Sound Effects": "sfx",
}
_DEMO_DRUMS = {"kick": "x.....x.x.......x.....x.x.......",
               "snare": "....x.......x.......x.......x.xx",
               "chh": "x.x.x.x.x.x.x.x.x.x.x.x.x.x.....",
               "ohh": "..............x.................",
               "crash": "x..............................."}
_DEMO_SFX = "39:1 52:1 58:1 61:1 | 72:1 76:1 79:2"


class Sd80Error(Exception):
    pass


def _raise_timer_resolution() -> None:
    """Windows sleeps in ~15 ms steps by default - far too coarse for music."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:  # pragma: no cover - best effort
            pass


class Sd80Controller:
    def __init__(self, db: InstrumentDB, backend: MidiBackend | None = None) -> None:
        self.db = db
        self.backend = backend or MidiBackend()
        self.device_id = 0x10
        self._lock = threading.RLock()
        self._cv = threading.Condition(self._lock)
        self._heap: list[tuple[float, int, int, str, list[int]]] = []
        self._seq = itertools.count()
        self._alive = True
        self.mode: str | None = None
        self._transport: dict | None = None
        self.channels: dict[str, dict[int, dict]] = {
            g: {c: self._fresh_channel(drum=(c == 10)) for c in range(1, 17)}
            for g in GROUPS
        }
        self._worker = threading.Thread(target=self._run_scheduler, daemon=True,
                                        name="sd80-scheduler")
        self._worker.start()

    # ---------------------------------------------------------------- state

    @staticmethod
    def _fresh_channel(drum: bool = False) -> dict:
        return {
            "kind": "drum" if drum else "inst",
            "instrument_id": None,
            "name": None,
            "volume": DEFAULT_VOLUME,
            "pan": DEFAULT_PAN,
            "expression": 127,
            "reverb_send": DEFAULT_REVERB,
            "chorus_send": 0,
            "sustain": False,
            "in_use": False,
        }

    def channel_state(self, group: str, channel: int) -> dict:
        with self._lock:
            return dict(self.channels[group][channel])

    def connection_warning(self) -> str | None:
        if self.backend.connected():
            return None
        return ("NOT CONNECTED: no MIDI port is open, so nothing sounds. Call sd80_init "
                "(auto-detects the SD-80) or open_midi_port; check that the SD-80 is "
                "powered on and connected by USB.")

    def transport(self) -> dict:
        with self._lock:
            t = self._transport
            if not t:
                return {"playing": False}
            elapsed = time.perf_counter() - t["t0"]
            if elapsed >= t["duration_s"]:
                return {"playing": False, "last": t["name"]}
            out = {"playing": True, "what": t["kind"], "name": t["name"],
                   "elapsed_s": round(max(0.0, elapsed), 1),
                   "remaining_s": round(t["duration_s"] - elapsed, 1)}
            if t.get("song_id"):
                out["song_id"] = t["song_id"]
            if t.get("bpm") and elapsed >= 0:
                beat = elapsed * t["bpm"] / 60.0 + t.get("start_beat", 0.0)
                one_pass = t.get("pass_beats") or 0
                if one_pass:
                    beat = t.get("start_beat", 0.0) + (beat - t.get("start_beat", 0.0)) % one_pass
                out["bar"] = int(beat // t["beats_per_bar"]) + 1
            return out

    def snapshot(self, all_channels: bool = False) -> dict:
        """Device state. Channels that were never touched are left out unless
        all_channels is set."""
        with self._lock:
            groups = {}
            for g, chans in self.channels.items():
                rows = {}
                for c, st in chans.items():
                    if all_channels or st["in_use"]:
                        rows[str(c)] = {k: v for k, v in st.items() if k != "in_use"}
                if rows or all_channels:
                    groups[g] = rows
            snap = {
                "mode": self.mode,
                "midi": {"connected": self.backend.connected(),
                         "ports": self.backend.port_names},
                "transport": self.transport(),
                "channels": groups,
            }
        warn = self.connection_warning()
        if warn:
            snap["warning"] = warn
        return snap

    # ---------------------------------------------------------------- midi io

    def _send(self, msg: list[int], group: str = "A") -> bool:
        if group not in GROUPS:
            raise Sd80Error(f"group must be A or B, got {group!r}")
        return self.backend.send(msg, group)

    def _schedule(self, when: float, group: str, msg: list[int], prio: int = PRIO_CTRL) -> None:
        with self._cv:
            heapq.heappush(self._heap, (when, prio, next(self._seq), group, msg))
            self._cv.notify()

    def _schedule_many(self, items: list[tuple[float, int, str, list[int]]]) -> None:
        with self._cv:
            for when, prio, group, msg in items:
                self._heap.append((when, prio, next(self._seq), group, msg))
            heapq.heapify(self._heap)
            self._cv.notify()

    def _run_scheduler(self) -> None:
        _raise_timer_resolution()
        while self._alive:
            due = []
            spin = False
            with self._cv:
                now = time.perf_counter()
                while self._heap and self._heap[0][0] <= now + 0.0003:
                    due.append(heapq.heappop(self._heap))
                if not due:
                    if self._heap:
                        wait = self._heap[0][0] - now
                        if wait > 0.003:   # sleep most of the gap ...
                            self._cv.wait(timeout=wait - 0.002)
                        else:              # ... and spin through the last 2 ms
                            spin = True
                    else:
                        self._cv.wait(timeout=0.25)
            if spin:
                time.sleep(0)
            for _when, _prio, _seq, group, msg in due:
                try:
                    self.backend.send(msg, group)
                except Exception:  # a failing port must not kill the scheduler
                    pass

    def _silence(self, hard: bool) -> list[str]:
        """Release everything that sounds. hard=True also cuts tails (CC120)."""
        touched = []
        for g in GROUPS:
            if not self.backend.port_names.get(g):
                continue
            for c in range(1, 17):
                ch = c - 1
                self.backend.send([0xB0 | ch, 64, 0], g)
                self.backend.send([0xB0 | ch, 123, 0], g)
                if hard:
                    self.backend.send([0xB0 | ch, 120, 0], g)
                self.backend.send([0xE0 | ch, 0x00, 0x40], g)
                self.channels[g][c]["sustain"] = False
            touched.append(g)
        return touched

    def _clear_playback(self, hard: bool = False) -> None:
        with self._cv:
            had = bool(self._heap) or self.transport()["playing"]
            self._heap.clear()
            self._transport = None
            self._cv.notify()
        if had or hard:
            self._silence(hard)

    # ---------------------------------------------------------------- init

    def connect(self) -> dict:
        """Open the auto-detected SD-80 ports that are not open yet."""
        found = self.backend.detect_sd80()
        opened = {}
        for g in GROUPS:
            if self.backend.port_names.get(g):
                opened[g] = self.backend.port_names[g]
            elif found.get(g):
                try:
                    opened[g] = self.backend.open_port(name=found[g], group=g)
                except Exception as e:  # port busy, driver error ...
                    opened[g] = None
                    opened[f"{g}_error"] = str(e)
            else:
                opened[g] = None
        return opened

    def init(self, mode: str = "native") -> dict:
        """Connect if needed, switch the sound generator mode (manual p.53) and
        put every part into a known state."""
        msg = sysex.set_mode(mode, self.device_id)
        if not self.backend.connected():
            self.connect()
        self._clear_playback(hard=True)
        sent_to = [g for g in GROUPS if self.backend.send(msg, g)]
        if sent_to:
            time.sleep(0.15)          # the module needs a moment after a mode switch
        with self._lock:
            # the mode is only known once the switch actually reached the module
            self.mode = mode if sent_to else None
            for g in GROUPS:
                for c in range(1, 17):
                    st = self._fresh_channel(drum=(c == 10))
                    self.channels[g][c] = st
                    ch = c - 1
                    for m in ([0xB0 | ch, 121, 0], [0xB0 | ch, 7, st["volume"]],
                              [0xB0 | ch, 10, st["pan"]], [0xB0 | ch, 91, st["reverb_send"]],
                              [0xB0 | ch, 93, st["chorus_send"]]):
                        self.backend.send(m, g)
        result = {"mode": mode, "connected": bool(sent_to),
                  "ports": self.backend.port_names}
        if mode == "native":
            # known starting point: Piano 1 everywhere, Standard Set on channel 10
            for g in sent_to:
                for c in range(1, 17):
                    self._program(g, c, self.db.get(DEFAULT_DRUM_SET if c == 10
                                                    else DEFAULT_INSTRUMENT))
                    self.channels[g][c]["in_use"] = False
        else:
            result["note"] = (f"{mode} mode: instrument_ids select Native-mode banks; the "
                              "Special sets are unavailable outside native mode")
        warn = self.connection_warning()
        if warn:
            result["warning"] = warn
        return result

    # ---------------------------------------------------------------- tones

    def _entry_or_error(self, instrument_id: str, kind: str | None = None) -> dict:
        try:
            return self.db.resolve(instrument_id, kind)
        except LookupError as e:
            raise Sd80Error(str(e)) from None

    def _program(self, group: str, channel: int, entry: dict) -> bool:
        ch = channel - 1
        sent = True
        for m in ([0xB0 | ch, 0, entry["bank_msb"]], [0xB0 | ch, 32, entry["bank_lsb"]],
                  [0xC0 | ch, entry["program"]]):
            sent = self._send(m, group) and sent
        with self._lock:
            self.channels[group][channel].update(
                kind=entry["kind"], instrument_id=entry["instrument_id"],
                name=entry["name"].strip(), in_use=True)
        return sent

    def mfx_hints(self, entry: dict, group: str, channel: int) -> list[str]:
        hints = []
        if not entry.get("mfx"):
            return hints
        if group != "A" or channel not in MFX_CHANNELS:
            alt = next((f"{iid} {name}" for iid, name in
                        self.db.variants(entry).get("other_maps", {}).items()
                        if iid.startswith(("sol", "con"))), None)
            hints.append(
                f"{entry['instrument_id']} {entry['name'].strip()} is an MFX-designed tone; "
                f"with factory settings only channels A1-A3 are routed to MFX, so on "
                f"{group}{channel} it sounds dry. Move it to channel 1-3"
                + (f" or use {alt} here." if alt else "."))
        with self._lock:
            users = [f"{g}{c}" for g in GROUPS for c, st in self.channels[g].items()
                     if st["in_use"] and st["instrument_id"]
                     and self.db.get(st["instrument_id"]).get("mfx")]
        if len(users) > 3:
            hints.append(f"{len(users)} channels hold MFX tones ({', '.join(users)}); "
                         "the SD-80 has three MFX units.")
        return hints

    def set_channel(self, group: str, channel: int, instrument_id: str | None = None,
                    **mix: int | None) -> dict:
        """Select a tone and / or set mixer values on one channel."""
        if group not in GROUPS:
            raise Sd80Error("group must be A or B")
        if not 1 <= channel <= 16:
            raise Sd80Error("channel must be 1..16")
        result: dict = {"channel": f"{group}{channel}"}
        hints: list[str] = []
        sent = self.backend.connected()
        if instrument_id:
            entry = self._entry_or_error(instrument_id)
            sent = self._program(group, channel, entry) and sent
            result["tone"] = self.db.view(entry)
            hints += self.mfx_hints(entry, group, channel)
            if entry["kind"] == "drum" and channel != 10:
                hints.append(f"{group}{channel} is now a drum part (any channel can be one).")
        applied = {}
        for key, value in mix.items():
            if value is None:
                continue
            if key == "sustain":
                cc, value = 64, 127 if value else 0
            elif key in _MIX_CC:
                cc = _MIX_CC[key]
            else:
                raise Sd80Error(f"unknown mixer value {key!r}")
            self.control_change(group, channel, cc, int(value))
            applied[key] = int(value)
        if applied:
            result["mix"] = applied
        if not instrument_id and not applied:
            raise Sd80Error("nothing to do: pass instrument_id and / or volume, pan, "
                            "reverb, chorus, expression")
        result["sent"] = sent
        warn = self.connection_warning()
        if warn:
            result["warning"] = warn
        if hints:
            result["hints"] = hints
        return result

    def set_instrument(self, group: str, channel: int, instrument_id: str,
                       kind: str | None = None) -> dict:
        """Select a tone: CC0=bank MSB, CC32=LSB(variation), PC=program."""
        if group not in GROUPS:
            raise Sd80Error("group must be A or B")
        if not 1 <= channel <= 16:
            raise Sd80Error("channel must be 1..16")
        entry = self._entry_or_error(instrument_id, kind)
        sent = self._program(group, channel, entry)
        out = {"group": group, "channel": channel, "sent": sent,
               "kind": entry["kind"], "instrument_id": entry["instrument_id"],
               "name": entry["name"].strip(), "map_name": entry["map_name"],
               "bank": {"msb": entry["bank_msb"], "lsb": entry["bank_lsb"],
                        "pc_listed": entry["pc"], "program": entry["program"]}}
        hints = self.mfx_hints(entry, group, channel)
        if hints:
            out["hints"] = hints
        return out

    def set_drum_set(self, group: str, channel: int, instrument_id: str) -> dict:
        return self.set_instrument(group, channel, instrument_id, kind="drum")

    # ---------------------------------------------------------------- controls

    def control_change(self, group: str, channel: int, controller: int, value: int,
                       record: bool = True) -> dict:
        if not 1 <= channel <= 16:
            raise Sd80Error("channel must be 1..16")
        if not 0 <= controller <= 127 or not 0 <= value <= 127:
            raise Sd80Error("controller/value must be 0..127")
        sent = self._send([0xB0 | (channel - 1), controller, value], group)
        if record:
            with self._lock:
                st = self.channels[group][channel]
                if controller in _STATE_KEY:
                    st[_STATE_KEY[controller]] = value
                    st["in_use"] = True
                elif controller == 64:
                    st["sustain"] = value >= 64
        return {"group": group, "channel": channel, "controller": controller,
                "value": value, "sent": sent}

    def all_notes_off(self, group: str | None = None, channel: int | None = None) -> dict:
        groups = [group] if group else list(GROUPS)
        channels = [channel] if channel else list(range(1, 17))
        sent = []
        for g in groups:
            for c in channels:
                if self._send([0xB0 | (c - 1), 123, 0], g):
                    sent.append(f"{g}{c}")
        return {"sent": bool(sent), "channels": sent}

    # ---------------------------------------------------------------- notes

    def note_on(self, group: str, channel: int, note: int, velocity: int = 100) -> dict:
        if not 1 <= channel <= 16:
            raise Sd80Error("channel must be 1..16")
        if not 0 <= note <= 127 or not 1 <= velocity <= 127:
            raise Sd80Error("note must be 0..127, velocity 1..127")
        sent = self._send([0x90 | (channel - 1), note, velocity], group)
        return {"group": group, "channel": channel, "note": note,
                "velocity": velocity, "sent": sent}

    def note_off(self, group: str, channel: int, note: int) -> dict:
        if not 1 <= channel <= 16 or not 0 <= note <= 127:
            raise Sd80Error("channel must be 1..16, note 0..127")
        sent = self._send([0x80 | (channel - 1), note, 0], group)
        return {"group": group, "channel": channel, "note": note, "sent": sent}

    def note(self, group: str, channel: int, note: int, velocity: int = 100,
             duration_ms: int = 500) -> dict:
        on = self.note_on(group, channel, note, velocity)
        duration_ms = max(20, min(int(duration_ms), 10000))
        self._schedule(time.perf_counter() + duration_ms / 1000, group,
                       [0x80 | (channel - 1), note, 0], PRIO_OFF)
        return {**on, "duration_ms": duration_ms}

    # ---------------------------------------------------------------- playback

    @staticmethod
    def _check_bpm(bpm: float) -> float:
        bpm = float(bpm)
        if not 20 <= bpm <= 300:
            raise Sd80Error("bpm must be 20..300")
        return bpm

    def play_compiled(self, compiled: Compiled, *, kind: str = "song",
                      song_id: str | None = None, start_bar: int = 1, loops: int = 1,
                      replace: bool = True) -> dict:
        """Send the tone / mix setup of a compiled song, then schedule its events."""
        bpm = self._check_bpm(compiled.bpm)
        total_bars = int(round(compiled.total_beats / compiled.beats_per_bar))
        if not 1 <= start_bar <= total_bars:
            raise Sd80Error(f"start_bar must be 1..{total_bars}")
        if not 1 <= loops <= 64:
            raise Sd80Error("loops must be 1..64")
        start_beat = (start_bar - 1) * compiled.beats_per_bar
        if replace:
            self._clear_playback()
        for g, msg, _ in compiled.setup:
            self._send(msg, g)
        with self._lock:
            for upd in compiled.channels:
                st = self.channels[upd["group"]][upd["channel"]]
                st.update({k: v for k, v in upd.items() if k not in ("group", "channel")})
                st["in_use"] = True
        spb = 60.0 / bpm
        pass_beats = compiled.total_beats - start_beat
        chase: dict[tuple, Event] = {}     # controller state reached before start_bar
        body: list[Event] = []
        for ev in compiled.events:
            if ev.beat >= start_beat - 1e-9:
                body.append(ev)
            elif ev.prio == PRIO_CTRL:
                chase[(ev.group, ev.msg[0], ev.msg[1] if ev.msg[0] & 0xF0 == 0xB0 else -1)] = ev
        for ev in chase.values():
            self._send(ev.msg, ev.group)
        base = time.perf_counter() + LEAD_IN_S
        items = []
        for loop in range(loops):
            shift = loop * pass_beats - start_beat
            for ev in body:
                items.append((base + (ev.beat + shift) * spb, ev.prio, ev.group, ev.msg))
        self._schedule_many(items)
        duration = pass_beats * loops * spb + LEAD_IN_S
        with self._lock:
            self._transport = {"kind": kind, "name": compiled.spec.name, "song_id": song_id,
                               "t0": base, "duration_s": duration - LEAD_IN_S, "bpm": bpm,
                               "beats_per_bar": compiled.beats_per_bar,
                               "start_beat": start_beat, "pass_beats": pass_beats}
        out = {"playing": True, "sent": self.backend.connected(),
               "duration_s": round(duration, 1), "bars": total_bars - start_bar + 1,
               "events": len(items)}
        if loops > 1:
            out["loops"] = loops
        warn = self.connection_warning()
        if warn:
            out["warning"] = warn
        return out

    def play_phrase(self, group: str, channel: int, notes: list[dict], bpm: float = 120,
                    lead_in_s: float = 0.15) -> dict:
        """Legacy REST helper: one-shot list of {note, velocity, start_beats, dur_beats}."""
        if group not in GROUPS:
            raise Sd80Error("group must be A or B")
        if not 1 <= channel <= 16:
            raise Sd80Error("channel must be 1..16")
        bpm = self._check_bpm(bpm)
        spb = 60.0 / bpm
        base = time.perf_counter() + lead_in_s
        ch = channel - 1
        items = []
        total = 0.0
        for n in notes:
            note, vel = int(n["note"]), int(n.get("velocity", 100))
            if not 0 <= note <= 127 or not 1 <= vel <= 127:
                raise Sd80Error("note must be 0..127, velocity 1..127")
            start = float(n.get("start_beats", 0)) * spb
            end = start + float(n.get("dur_beats", 1)) * spb
            if start < 0 or end <= start:
                raise Sd80Error("start_beats must be >= 0 and dur_beats > 0")
            total = max(total, end)
            items.append((base + start, PRIO_ON, group, [0x90 | ch, note, vel]))
            items.append((base + end, PRIO_OFF, group, [0x80 | ch, note, 0]))
        self._schedule_many(items)
        return {"group": group, "channel": channel, "bpm": bpm, "notes": len(notes),
                "events": len(items), "duration_s": round(total, 3),
                "sent": self.backend.connected()}

    # ---------------------------------------------------------------- audition

    def _demo_phrase(self, entry: dict, bpb: float = 4.0) -> notation.Parsed:
        if entry["kind"] == "drum":
            resolver = lambda name: self.db.resolve_drum_key(entry["instrument_id"], name)  # noqa: E731
            if "sfx" in entry.get("tags", []):
                return notation.parse_notes(_DEMO_SFX, resolve_drum=resolver)
            return notation.parse_grid(_DEMO_DRUMS, resolve_drum=resolver)
        phrase = notation.parse_notes(
            _DEMO_PHRASES[_DEMO_FOR_CATEGORY.get(entry["category"], "line")],
            beats_per_bar=bpb)
        rng = entry.get("range")
        if rng and phrase.notes:
            lo = min(n.note for n in phrase.notes)
            hi = max(n.note for n in phrase.notes)

            def badness(shift: int) -> tuple[int, float]:
                outside = sum(1 for n in phrase.notes
                              if not rng[0] <= n.note + shift <= rng[1])
                return outside, abs((lo + hi) / 2 + shift - (rng[0] + rng[1]) / 2)
            shift = min((12 * k for k in range(-4, 5)), key=badness)
            for n in phrase.notes:
                n.note = max(0, min(127, n.note + shift))
        return phrase

    def audition(self, instrument_ids: list[str], *, notes: str | None = None,
                 bpm: float = 100, channel: int | None = None, group: str = "A",
                 gap_beats: float = 2.0, velocity: int = 96) -> dict:
        """Play the same phrase on several tones, one after another, so a
        listener can compare them. Each tone gets its own demo phrase unless
        ``notes`` is given. The channel's previous tone is restored afterwards."""
        if not instrument_ids:
            raise Sd80Error("give at least one instrument_id")
        if len(instrument_ids) > 12:
            raise Sd80Error("at most 12 tones per audition")
        if group not in GROUPS:
            raise Sd80Error("group must be A or B")
        bpm = self._check_bpm(bpm)
        entries = [self._entry_or_error(i) for i in instrument_ids]
        spb = 60.0 / bpm
        self._clear_playback()
        items: list[tuple[float, int, str, list[int]]] = []
        order = []
        restore: dict[int, dict] = {}
        t = 0.0  # beats
        base = time.perf_counter() + 0.05
        for i, e in enumerate(entries, 1):
            ch_no = channel or (10 if e["kind"] == "drum" else 1)
            if not 1 <= ch_no <= 16:
                raise Sd80Error("channel must be 1..16")
            ch = ch_no - 1
            if ch_no not in restore:
                restore[ch_no] = self.channel_state(group, ch_no)
            if notes:
                resolver = None
                if e["kind"] == "drum":
                    resolver = lambda name, _id=e["instrument_id"]: \
                        self.db.resolve_drum_key(_id, name)  # noqa: E731
                try:
                    phrase = notation.parse_notes(notes, default_velocity=velocity,
                                                  resolve_drum=resolver)
                except notation.NotationError as err:
                    raise Sd80Error(str(err)) from None
            else:
                phrase = self._demo_phrase(e)
            if not phrase.notes:
                raise Sd80Error("the audition phrase has no notes")
            when = base + t * spb
            for m in ([0xB0 | ch, 123, 0], [0xB0 | ch, 0, e["bank_msb"]],
                      [0xB0 | ch, 32, e["bank_lsb"]], [0xC0 | ch, e["program"]]):
                items.append((when, PRIO_CTRL, group, m))
            start = t + 0.25 * bpm / 60.0          # 250 ms for the tone change to settle
            for n in phrase.notes:
                items.append((base + (start + n.start) * spb, PRIO_ON, group,
                              [0x90 | ch, n.note, n.vel]))
                items.append((base + (start + n.start + n.dur) * spb, PRIO_OFF, group,
                              [0x80 | ch, n.note, 0]))
            row = {"order": i, "id": e["instrument_id"], "name": e["name"].strip(),
                   "map": e["map_name"], "starts_at_s": round((start * spb), 1),
                   "channel": f"{group}{ch_no}"}
            if e.get("mfx") and (group != "A" or ch_no not in MFX_CHANNELS):
                row["note"] = "MFX tone on a non-MFX channel: sounds dry"
            order.append(row)
            t = start + phrase.length + gap_beats
        end = base + t * spb
        for ch_no, st in restore.items():
            prev = st.get("instrument_id") or (DEFAULT_DRUM_SET if st["kind"] == "drum"
                                               else DEFAULT_INSTRUMENT)
            e = self.db.get(prev)
            ch = ch_no - 1
            for m in ([0xB0 | ch, 0, e["bank_msb"]], [0xB0 | ch, 32, e["bank_lsb"]],
                      [0xC0 | ch, e["program"]]):
                items.append((end, PRIO_CTRL, group, m))
        self._schedule_many(items)
        with self._lock:
            self._transport = {"kind": "audition", "name": f"audition of {len(entries)} tones",
                               "song_id": None, "t0": base, "duration_s": t * spb, "bpm": None,
                               "beats_per_bar": 4.0}
        out = {"playing": True, "sent": self.backend.connected(),
               "duration_s": round(t * spb, 1), "order": order,
               "ask_the_listener": "Which one fits best? (they play in this order)"}
        warn = self.connection_warning()
        if warn:
            out["warning"] = warn
        return out

    # ---------------------------------------------------------------- stop

    def stop(self) -> dict:
        was = self.transport()
        self._clear_playback(hard=True)
        return {"stopped": True, "was_playing": was.get("playing", False),
                "sent": self.backend.connected()}

    def close(self) -> None:
        self._alive = False
        with self._cv:
            self._cv.notify()
