"""Parse Roland's official Cakewalk Instrument Definition file (SD-80.ins).

The .INS file (Native mode only, per its readme) provides:
  - patch name tables per bank  (Patch[N] where N = bank_msb*128 + bank_lsb)
  - GM2-Default banks (MSB 121/120) with GM2-standard names - useful as
    search aliases for the same tone slots in the native maps
  - per-drum-set note maps using Cakewalk's "BasedOn=" inheritance
It is used to *validate* the dictionary built from the official sound lists
and to add a GM2 name layer; official-list names stay canonical.
"""

from __future__ import annotations

import re
from pathlib import Path

_PREFIX_PC_LSB = re.compile(r"^\d{1,3}/\d{1,2}\s+")
_PREFIX_PC = re.compile(r"^\d{1,3}\s+")


def _decode(path: Path) -> str:
    return path.read_bytes().decode("cp932")


def parse_ins(path: Path) -> dict:
    lines = _decode(path).splitlines()
    sections: dict[str, list[str]] = {}
    cur = None
    for ln in lines:
        if ln.startswith(";") or not ln.strip():
            continue
        m = re.match(r"^\[([^\]]+)\]", ln)
        if m:
            cur = m.group(1)
            sections[cur] = []
            continue
        if cur:
            sections[cur].append(ln.strip())

    # bank number for each patch-name section, from the instrument definition
    bank_of: dict[str, tuple[int, int]] = {}
    for sec in ("Edirol SD-80", "Edirol SD-80 Drumsets"):
        for ln in sections.get(sec, []):
            m = re.match(r"^Patch\[(\d+)\]=", ln)
            if m:
                n = int(m.group(1))
                bank_of[ln.split("=", 1)[1]] = (n // 128, n % 128)

    patches: dict[str, dict] = {}
    for name, bank in bank_of.items():
        if name not in sections:
            continue
        names: dict[int, str] = {}
        for ln in sections[name]:
            if "=" not in ln:
                continue
            key, val = ln.split("=", 1)
            if not key.strip().isdigit():
                continue
            val = val.strip()
            if bank[0] == 121:  # GM2 names carry a "NNN/L" prefix
                val = _PREFIX_PC_LSB.sub("", val)
            names[int(key)] = val
        patches[name] = {"msb": bank[0], "lsb": bank[1], "names": names}

    # drum note maps with BasedOn inheritance
    note_maps: dict[str, dict] = {}
    for name, body in sections.items():
        if name in bank_of or name in ("Category",) or name.startswith(("GM2", "Edirol")):
            continue
        based_on = None
        notes: dict[int, str] = {}
        for ln in body:
            if ln.lower().startswith("basedon="):
                based_on = ln.split("=", 1)[1].strip()
            elif "=" in ln:
                key, val = ln.split("=", 1)
                if key.strip().isdigit():
                    notes[int(key)] = val.strip()
        if based_on is not None or notes:
            note_maps[name] = {"based_on": based_on, "notes": notes}

    def resolve(set_name: str, seen: set[str] | None = None) -> dict[int, str]:
        seen = seen or set()
        if set_name in seen or set_name not in note_maps:
            return {}
        seen.add(set_name)
        nm = note_maps[set_name]
        out = dict(resolve(nm["based_on"], seen)) if nm["based_on"] else {}
        out.update(nm["notes"])
        return out

    resolved_notes = {k: resolve(k) for k in note_maps}

    categories = {}
    for ln in sections.get("Category", []):
        if "=" in ln:
            key, val = ln.split("=", 1)
            if key.strip().isdigit():
                categories[int(key)] = val.strip()

    return {"patches": patches, "note_maps": resolved_notes,
            "categories": categories, "bank_of": bank_of}


def cross_check(ins: dict, instruments: list[dict], drum_sets: list[dict]) -> dict:
    """Compare .INS patch/note names with the official-list dictionary."""
    by_bank: dict[tuple[int, int, int], dict] = {
        (e["bank_msb"], e["bank_lsb"], e["program"]): e
        for e in list(instruments) + list(drum_sets)}
    mismatches, missing, matched = [], [], 0

    for sec, p in ins["patches"].items():
        msb, lsb = p["msb"], p["lsb"]
        if sec.startswith("GM2") or sec.startswith("SD80 User"):
            continue
        for pc, name in p["names"].items():
            entry = by_bank.get((msb, lsb, pc))
            if entry is None:
                missing.append({"section": sec, "msb": msb, "lsb": lsb, "pc": pc,
                                "ins_name": name})
            elif entry["name"].rstrip() != name.rstrip():
                mismatches.append({"instrument_id": entry["instrument_id"],
                                   "official": entry["name"], "ins": name})
            else:
                matched += 1

    drum_by_id = {d["instrument_id"]: d for d in drum_sets}
    drum_mismatches = []
    drum_matched = 0
    for sec, notes in ins["note_maps"].items():
        for d in drum_by_id.values():
            if d["name"].rstrip().lower() == sec.rstrip().lower():
                for note, name in notes.items():
                    ours = d["keys"].get(str(note))
                    if ours is None:
                        drum_mismatches.append({"set": d["instrument_id"], "note": note,
                                                "ins": name, "official": None})
                    elif ours.rstrip() != name.rstrip():
                        drum_mismatches.append({"set": d["instrument_id"], "note": note,
                                                "official": ours, "ins": name})
                    else:
                        drum_matched += 1
                break

    # GM2 default names -> alias per (pc, lsb) of the Classical map
    gm2 = {}
    for sec, p in ins["patches"].items():
        if sec.startswith("GM2 Default") and not sec.endswith("Drums"):
            for pc, name in p["names"].items():
                gm2[(pc, p["lsb"])] = name
    return {"matched": matched, "mismatches": mismatches, "missing": missing,
            "gm2_names": gm2, "drum_matched": drum_matched,
            "drum_mismatches": drum_mismatches}


# ---------------------------------------------------------------- Cubase script

_CUBASE_PATCH = re.compile(r"^\[(p[23]),(\d+),(\d+),(-?\d+)\](.*)$")


def parse_cubase_script(path: Path) -> dict:
    """Parse a Cubase patchname script (e.g. unofficial 'roland sd-90.txt')."""
    text = path.read_bytes().decode("cp932", errors="replace")
    mel, drum_sets = [], []
    for ln in text.splitlines():
        m = _CUBASE_PATCH.match(ln.strip())
        if not m:
            continue
        kind, a, msb, lsb, name = m.groups()
        name = name.split("\t")[0].strip()
        if int(lsb) < 0:
            drum_sets.append({"pc": int(a), "msb": int(msb), "name": name})
        else:
            mel.append({"program": int(a), "msb": int(msb), "lsb": int(lsb),
                        "name": name})
    return {"melodic": mel, "drum_sets": drum_sets}


def cubase_cross_check(cubase: dict, instruments: list[dict],
                       drum_sets: list[dict]) -> dict:
    """Validate the dictionary against a Cubase script (third source).

    The script names are lower quality (typos), so only slot coverage and
    agreement counts are reported; names are NOT merged.
    """
    by_slot = {(e["bank_msb"], e["bank_lsb"], e["program"]): e
               for e in list(instruments) + list(drum_sets)}

    def norm(s: str) -> str:
        return re.sub(r"\s+", " ", s).strip().lower()

    matched, diffs, extras = 0, [], 0
    for it in cubase["melodic"]:
        e = by_slot.get((it["msb"], it["lsb"], it["program"]))
        if e is None:
            extras += 1
        elif norm(e["name"]) == norm(it["name"]):
            matched += 1
        else:
            diffs.append({"instrument_id": e["instrument_id"],
                          "official": e["name"], "cubase": it["name"]})

    set_matched, set_diffs = 0, []
    for it in cubase["drum_sets"]:
        e = by_slot.get((it["msb"], 0, it["pc"]))
        if e is None:
            extras += 1
        elif norm(e["name"]) == norm(it["name"]):
            set_matched += 1
        else:
            set_diffs.append({"instrument_id": e["instrument_id"],
                              "official": e["name"], "cubase": it["name"]})
    return {"melodic_entries": len(cubase["melodic"]), "matched": matched,
            "diffs": diffs, "extra_slots": extras,
            "drum_sets": len(cubase["drum_sets"]), "drum_set_matched": set_matched,
            "drum_set_diffs": set_diffs}
