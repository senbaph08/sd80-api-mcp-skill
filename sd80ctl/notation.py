"""Compact text notation for notes, drums and controller moves.

Written for LLMs: short, line-oriented, and checked - bar lines are verified
against the time signature and mistakes come back as warnings instead of a
silently shifted song.

Melodic notation (whitespace separated tokens)
    C4:1            note C4 (middle C = 60) lasting 1 beat (a quarter note)
    F#3:0.5  Bb2:1/3  60:2      sharps / flats, fractions, MIDI numbers
    C4+E4+G4:2      chord (notes sounding together)
    R:1             rest ("r" and "_" work too)
    C4              no duration = 1 beat
    C4:1@110  C4:1@mf           velocity 1-127 or pp p mp mf f ff
    C4:2~ | C4:2    "~" ties the note into the next one of the same pitch
    |               bar line - optional, but every bar is then length-checked
    [C2:1 G2:1]*4   repeat a group
    kick:1 snare:1  on a drum channel: drum names instead of pitches

Controller tokens (do not take up time)
    ped=on ped=off              sustain pedal
    expr=90  mod=40  vol=100  pan=64  rev=60  cho=30  cc74=100
    bend=1.5                    pitch bend in semitones (default range +-2)
    expr=40>110:4               ramp from 40 to 110 over 4 beats (also bend)

Drum grid (one string per drum, one character per step, default 16th notes)
    {"kick": "x...x...x...x...", "snare": "....x.......x...", "chh": "x.x.x.x.x.x.x.x."}
    x hit   X accent   o soft   1-9 velocity (x14)   . or - rest
    "|" and spaces are ignored, so "x...|x...|x...|x..." is fine.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Callable

DrumResolver = Callable[[str], tuple[int, "str | None"]]

_PITCH = re.compile(r"^([A-Ga-g])([#b♯♭]?)(-?\d)$")
_SEMITONE = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
_DYNAMICS = {"ppp": 20, "pp": 35, "p": 50, "mp": 65, "mf": 80, "f": 96, "ff": 112, "fff": 127}
_CONTROL_NAMES = {
    "ped": 64, "pedal": 64, "sustain": 64, "mod": 1, "modulation": 1, "vol": 7,
    "volume": 7, "pan": 10, "expr": 11, "expression": 11, "rev": 91, "reverb": 91,
    "cho": 93, "chorus": 93, "cutoff": 74, "reso": 71, "resonance": 71,
    "attack": 73, "release": 72, "porta": 5,
}
_GRID_VELOCITY = {"x": 100, "X": 122, "o": 60}
_EPS = 1e-6


class NotationError(ValueError):
    """Unparseable notation; the message names the offending token."""


@dataclass
class Note:
    start: float      # beats from the start of the part
    dur: float        # beats
    note: int
    vel: int


@dataclass
class Control:
    start: float
    kind: str         # "cc" | "bend"
    number: int       # controller number (unused for bend)
    value: int        # 0-127, or 0-16383 for bend


@dataclass
class Parsed:
    notes: list[Note] = field(default_factory=list)
    controls: list[Control] = field(default_factory=list)
    length: float = 0.0
    warnings: list[str] = field(default_factory=list)
    bars_marked: bool = False


def note_number(token: str) -> int | None:
    """'C4' -> 60, 'F#3' -> 54, 'Bb2' -> 46, '60' -> 60; None if not a pitch."""
    t = token.strip()
    if t.isdigit():
        n = int(t)
        return n if 0 <= n <= 127 else None
    m = _PITCH.match(t)
    if not m:
        return None
    letter, acc, octave = m.groups()
    n = 12 * (int(octave) + 1) + _SEMITONE[letter.lower()]
    n += {"#": 1, "♯": 1, "b": -1, "♭": -1}.get(acc, 0)
    return n if 0 <= n <= 127 else None


def _duration(text: str, token: str) -> float:
    try:
        value = float(Fraction(text)) if "/" in text else float(text)
    except (ValueError, ZeroDivisionError):
        raise NotationError(f"bad duration {text!r} in {token!r}: use beats such as "
                            "1, 0.5 or 1/3") from None
    if not 0 < value <= 256:
        raise NotationError(f"duration must be > 0 beats in {token!r}")
    return value


def _velocity(text: str, token: str) -> int:
    if text.lower() in _DYNAMICS:
        return _DYNAMICS[text.lower()]
    if text.isdigit() and 1 <= int(text) <= 127:
        return int(text)
    raise NotationError(f"bad velocity {text!r} in {token!r}: use 1-127 or pp/p/mp/mf/f/ff")


def _expand_groups(tokens: list[str]) -> list[str]:
    """Expand '[ a b ]*3' groups (nesting allowed)."""
    out: list[str] = []
    stack: list[list[str]] = []
    for tok in tokens:
        if tok == "[":
            stack.append([])
            continue
        if tok.startswith("]"):
            if not stack:
                raise NotationError("']' without a matching '['")
            m = re.fullmatch(r"\](?:[*xX](\d+))?", tok)
            if not m:
                raise NotationError(f"bad repeat {tok!r}: write ]*4")
            times = int(m.group(1) or 1)
            if not 1 <= times <= 128:
                raise NotationError("repeat count must be 1-128")
            body = stack.pop() * times
            (stack[-1] if stack else out).extend(body)
            continue
        (stack[-1] if stack else out).append(tok)
    if stack:
        raise NotationError("'[' without a matching ']'")
    return out


def _tokenize(text: str) -> list[str]:
    spaced = re.sub(r"\[", " [ ", text)
    spaced = re.sub(r"\](?:[*xX]\d+)?", lambda m: f" {m.group(0)} ", spaced)
    spaced = spaced.replace("|", " | ")
    return _expand_groups(spaced.split())


def _bend_value(semitones: float, bend_range: float) -> int:
    v = 8192 + round(max(-1.0, min(1.0, semitones / bend_range)) * 8191)
    return max(0, min(16383, v))


def _parse_control(token: str, cursor: float, bend_range: float) -> list[Control]:
    name, _, rhs = token.partition("=")
    name = name.lower()
    ramp_dur = None
    if ">" in rhs:
        rhs, _, tail = rhs.partition(":")
        if not tail:
            raise NotationError(f"ramp {token!r} needs a duration: expr=40>110:4")
        ramp_dur = _duration(tail, token)
    elif ":" in rhs:
        raise NotationError(f"{token!r}: only ramps (a>b:beats) take a duration")

    def number(text: str) -> float:
        t = text.lower()
        if t in ("on", "down"):
            return 127
        if t in ("off", "up"):
            return 0
        try:
            return float(t)
        except ValueError:
            raise NotationError(f"bad value {text!r} in {token!r}") from None

    if name == "bend":
        def conv(x: float) -> int:
            return _bend_value(x, bend_range)
        kind, num = "bend", 0
    else:
        m = re.fullmatch(r"cc(\d{1,3})", name)
        if m:
            num = int(m.group(1))
        elif name in _CONTROL_NAMES:
            num = _CONTROL_NAMES[name]
        else:
            raise NotationError(
                f"unknown control {name!r} in {token!r}: use ped, mod, expr, vol, pan, "
                "rev, cho, cutoff, reso, bend or cc<number>")
        if not 0 <= num <= 127:
            raise NotationError(f"controller number out of range in {token!r}")

        def conv(x: float) -> int:
            return max(0, min(127, round(x)))
        kind = "cc"

    if ramp_dur is None:
        return [Control(cursor, kind, num, conv(number(rhs)))]
    a_text, _, b_text = rhs.partition(">")
    a, b = number(a_text), number(b_text)
    steps = max(2, min(64, math.ceil(ramp_dur * 8)))
    out = []
    last = None
    for i in range(steps + 1):
        v = conv(a + (b - a) * i / steps)
        if v != last:
            out.append(Control(cursor + ramp_dur * i / steps, kind, num, v))
            last = v
    return out


def parse_notes(text: str, *, beats_per_bar: float = 4.0, default_velocity: int = 96,
                transpose: int = 0, bend_range: float = 2.0,
                resolve_drum: DrumResolver | None = None, label: str = "") -> Parsed:
    """Parse one voice of melodic / drum-name notation into timed notes."""
    out = Parsed()
    where = f"{label}: " if label else ""
    cursor = 0.0
    bar_start = 0.0
    bar_no = 1
    bar_has_content = False
    pending_ties: dict[int, Note] = {}

    def close_bar() -> None:
        """A bar line: check the bar's length and snap to the next bar start,
        so one miscounted bar cannot shift everything after it."""
        nonlocal cursor, bar_start, bar_no, bar_has_content
        if not bar_has_content:      # leading or doubled bar line
            return
        length = cursor - bar_start
        # a note or rest may span several whole bars ("R:8 |" in 4/4)
        bars = max(1, math.ceil(length / beats_per_bar - _EPS))
        if abs(length - bars * beats_per_bar) > _EPS:
            out.warnings.append(
                f"{where}bar {bar_no} has {length:g} beats, expected "
                f"{beats_per_bar:g} - padded with a rest to the next bar line")
        bar_start += bars * beats_per_bar
        cursor = bar_start
        bar_no += bars
        bar_has_content = False

    for tok in _tokenize(text or ""):
        if tok == "|":
            out.bars_marked = True
            close_bar()
            continue
        if "=" in tok:
            out.controls.extend(_parse_control(tok, cursor, bend_range))
            continue
        body = tok
        tie = body.endswith("~")
        if tie:
            body = body[:-1]
        vel = default_velocity
        dur = 1.0
        if "@" in body:
            body, _, vtxt = body.rpartition("@")
            if ":" in vtxt:  # written as C4@100:2
                vtxt, _, dtxt = vtxt.partition(":")
                dur = _duration(dtxt, tok)
            vel = _velocity(vtxt, tok)
        if ":" in body:
            body, _, dtxt = body.partition(":")
            dur = _duration(dtxt, tok)
        if not body:
            raise NotationError(f"{where}missing pitch in {tok!r}")
        bar_has_content = True
        if body.lower() in ("r", "_", "rest"):
            cursor += dur
            continue
        pitches = []
        for p in body.split("+"):
            n = note_number(p)
            if n is not None:
                n += transpose
            if n is None and resolve_drum is not None:
                try:
                    n, warn = resolve_drum(p.replace("_", " "))
                except LookupError as e:
                    raise NotationError(f"{where}{e}") from None
                if warn:
                    out.warnings.append(f"{where}{warn}")
            if n is None:
                raise NotationError(
                    f"{where}cannot read {p!r} in {tok!r}: write pitches as C4, F#3, "
                    "Bb2 or a MIDI number, durations after ':' (C4:0.5), rests as R:1")
            if not 0 <= n <= 127:
                raise NotationError(f"{where}{p!r} is outside MIDI range after transpose")
            pitches.append(n)
        for n in pitches:
            held = pending_ties.pop(n, None)
            if held is not None and abs(held.start + held.dur - cursor) < 1e-3:
                held.dur += dur
                note = held
            else:
                note = Note(cursor, dur, n, vel)
                out.notes.append(note)
            if tie:
                pending_ties[n] = note
        cursor += dur

    if out.bars_marked and bar_has_content:
        # a short final bar is padded silently: the phrase simply ends there
        length = cursor - bar_start
        cursor = bar_start + beats_per_bar * max(1, math.ceil(length / beats_per_bar - _EPS))
    out.length = cursor
    return out


def parse_grid(rows: dict[str, str], *, step: float = 0.25,
               resolve_drum: DrumResolver | None = None, label: str = "") -> Parsed:
    """Parse a step grid ({'kick': 'x...x...', ...}) into timed notes."""
    out = Parsed()
    where = f"{label}: " if label else ""
    if not rows:
        return out
    if not 0.01 <= step <= 16:
        raise NotationError(f"{where}step must be 0.01-16 beats (0.25 = 16th note)")
    lengths = {}
    for name, row in rows.items():
        if not isinstance(row, str):
            raise NotationError(f"{where}grid row {name!r} must be a string like 'x...x...'")
        n = note_number(str(name)) if str(name).isdigit() else None
        if n is None:
            if resolve_drum is None:
                raise NotationError(f"{where}drum grid used on a non-drum track")
            try:
                n, warn = resolve_drum(str(name).replace("_", " "))
            except LookupError as e:
                raise NotationError(f"{where}{e}") from None
            if warn:
                out.warnings.append(f"{where}{warn}")
        pos = 0
        for ch in row:
            if ch in " |":
                continue
            if ch in ".-":
                pos += 1
                continue
            if ch in _GRID_VELOCITY:
                vel = _GRID_VELOCITY[ch]
            elif ch in "123456789":
                vel = int(ch) * 14
            else:
                raise NotationError(
                    f"{where}bad grid character {ch!r} in row {name!r}: use x X o "
                    "1-9 for hits and . for rests")
            out.notes.append(Note(pos * step, step, n, vel))
            pos += 1
        lengths[name] = pos
    longest = max(lengths.values())
    short = [f"{k} ({v})" for k, v in lengths.items() if v != longest]
    if short:
        out.warnings.append(f"{where}grid rows differ in length (longest {longest} steps): "
                            + ", ".join(short))
    out.length = longest * step
    return out
