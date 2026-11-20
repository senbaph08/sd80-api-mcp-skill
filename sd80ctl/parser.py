"""Parse the official Roland SD-80/SD-90 instrument lists into a tone dictionary.

Sources (SD80_INSTLIST folder, classic-Mac CR line endings, tab-separated):
  SD_inst.txt  Native Instruments List  (4 maps x PC/LSB) + Special 1/2 sets
  SD_drum.txt  Drum Set List (4 maps) + per-key drum tone tables
  SD_wave.txt  Wave list (internal PCM waveforms)

Bank numbers are used exactly as printed in the official lists:
  melodic : MSB 96=Classical 97=Contemporary 98=Solo 99=Enhanced 80=Special1 81=Special2
  drums   : MSB 104=Classical 105=Contemporary 106=Solo 107=Enhanced
Selection on the device is CC0(MSB) -> CC32(LSB=variation) -> Program Change.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from . import tonemeta

# ---------------------------------------------------------------- constants

MAPS = {
    "cla": {"name": "Classical", "msb": 96},
    "con": {"name": "Contemporary", "msb": 97},
    "sol": {"name": "Solo", "msb": 98},
    "enh": {"name": "Enhanced", "msb": 99},
    "sp1": {"name": "Special 1", "msb": 80},
    "sp2": {"name": "Special 2", "msb": 81},
}
DRUM_MAPS = {
    "dcla": {"name": "Classical", "msb": 104},
    "dcon": {"name": "Contemporary", "msb": 105},
    "dsol": {"name": "Solo", "msb": 106},
    "denh": {"name": "Enhanced", "msb": 107},
}
MAP_ORDER = ["cla", "con", "sol", "enh", "sp1", "sp2"]
DRUM_MAP_ORDER = ["dcla", "dcon", "dsol", "denh"]

def _read_lines(path: Path) -> list[str]:
    text = path.read_bytes().decode("ascii", errors="replace")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.split("\n")


def _is_int(s: str) -> bool:
    return s.strip().isdigit()


def _clean(name: str) -> str:
    return name.replace("#", " ").strip()


def _instrument_id(map_key: str, pc: int, lsb: int) -> str:
    return f"{map_key}-{pc:03d}-{lsb:02d}"


# ---------------------------------------------------------------- SD_inst.txt

def parse_instruments(path: Path) -> tuple[list[dict], list[dict]]:
    lines = _read_lines(path)
    # split main list / special-set list at the section banner
    special_start = None
    for i, ln in enumerate(lines):
        if "Special Set Instruments List" in ln:
            special_start = i
            break
    if special_start is None:
        raise ValueError("SD_inst.txt: Special Set section not found")

    instruments: dict[str, dict] = {}

    # --- main list: rows are [PC] LSB (MSB name)x4. Continuation rows (same PC,
    # next LSB) start with an empty PC cell, so LSB is always field index 1.
    pc = 0
    for ln in lines[:special_start]:
        fields = ln.split("\t")
        if len(fields) < 10 or not all(f.strip() for f in (fields[1], fields[2])):
            continue
        try:
            if fields[0].strip():
                pc = int(fields[0])
            lsb = int(fields[1])
            entries = []
            for m in range(4):
                msb = int(fields[2 + m * 2])
                raw = fields[3 + m * 2]
                entries.append((msb, raw.strip()))
        except (ValueError, IndexError):
            continue
        if not (1 <= pc <= 128 and 0 <= lsb <= 127):
            continue
        for (msb, raw), map_key in zip(entries, MAP_ORDER):
            if msb not in (96, 97, 98, 99):
                continue
            same_as = raw == "->"
            name = "" if same_as else _clean(raw)
            iid = _instrument_id(map_key, pc, lsb)
            instruments[iid] = {
                "instrument_id": iid,
                "kind": "inst",
                "map": map_key,
                "map_name": MAPS[map_key]["name"],
                "name": name,
                "pc": pc,
                "program": pc - 1,
                "lsb": lsb,
                "bank_msb": MAPS[map_key]["msb"],
                "bank_lsb": lsb,
                "same_as": _instrument_id("cla", pc, lsb) if same_as else None,
            }

    # --- special sets: rows hold Special1 and Special2 side by side, with
    # optional empty padding cells; '#' marks tones also used in the Enhance Map
    for ln in lines[special_start + 1:]:
        t = [f.strip() for f in ln.split("\t") if f.strip()]
        if len(t) < 4 or not _is_int(t[0]):
            continue
        try:
            halves = []
            i = 0
            for _ in range(2):
                pc, lsb, msb = int(t[i]), int(t[i + 1]), int(t[i + 2])
                map_key = {80: "sp1", 81: "sp2"}.get(msb)
                if map_key is None:
                    raise ValueError(f"unexpected MSB {msb}")
                raw_name = t[i + 3]
                i += 4
                if i < len(t) and t[i] == "#":
                    enhanced = True
                    i += 1
                else:
                    enhanced = "#" in raw_name
                halves.append((map_key, pc, lsb, _clean(raw_name), enhanced))
        except (ValueError, IndexError):
            continue
        for map_key, pc, lsb, name, enhanced in halves:
            if not name:
                continue
            iid = _instrument_id(map_key, pc, lsb)
            instruments[iid] = {
                "instrument_id": iid,
                "kind": "inst",
                "map": map_key,
                "map_name": MAPS[map_key]["name"],
                "name": name,
                "pc": pc,
                "program": pc - 1,
                "lsb": lsb,
                "bank_msb": MAPS[map_key]["msb"],
                "bank_lsb": lsb,
                "same_as": None,
                "also_in_enhanced": enhanced,
            }

    # resolve "->" aliases from the Classical map and decorate all entries
    resolved = []
    for iid in sorted(instruments, key=lambda k: (MAP_ORDER.index(instruments[k]["map"]),
                                                  instruments[k]["pc"], instruments[k]["lsb"])):
        e = instruments[iid]
        if e["same_as"]:
            src = instruments.get(e["same_as"])
            e["name"] = src["name"] if src else "same as Classical"
        resolved.append(e)
    return resolved, []


# ---------------------------------------------------------------- SD_drum.txt

_MAP_HDR = re.compile(r"^(Classcal|Contemporary|Solo|Enhanced)\s+Map\(BANK MSB/LSB=(\d+)/(\d+)\)",
                      re.IGNORECASE)
_SET_NAME_FIX = {"Classcal": "Classical"}


def parse_drums(path: Path) -> list[dict]:
    lines = _read_lines(path)
    sets: dict[str, dict] = {}
    keys_by_map: dict[str, dict[int, dict[int, str]]] = {}
    classical_keys: dict[int, str] = {}

    section = "list"  # list -> table
    cur_map: str | None = None
    cur_pcs: list[int] = []
    cur_names: list[str] = []

    for ln in lines:
        m = _MAP_HDR.match(ln.strip())
        if m:
            display = _SET_NAME_FIX.get(m.group(1), m.group(1))
            msb = int(m.group(2))
            cur_map = next(k for k, v in DRUM_MAPS.items() if v["msb"] == msb
                           and v["name"].lower() == display.lower())
            keys_by_map[cur_map] = {}
            cur_pcs, cur_names = [], []
            section = "table"
            continue
        fields = [f.strip() for f in ln.split("\t")]
        if not fields or all(f == "" for f in fields):
            continue

        if section == "list":
            # rows: PC, MSB, name, MSB, name, MSB, name, MSB, name
            if len(fields) < 9 or not _is_int(fields[0]):
                continue
            try:
                pc = int(fields[0])
                cells = [(int(fields[1 + i * 2]), fields[2 + i * 2]) for i in range(4)]
            except (ValueError, IndexError):
                continue
            if not (1 <= pc <= 128):
                continue
            for (msb, raw), map_key in zip(cells, DRUM_MAP_ORDER):
                if msb not in (104, 105, 106, 107):
                    continue
                same_as = raw == "->"
                iid = _instrument_id(map_key, pc, 0)
                sets[iid] = {
                    "instrument_id": iid,
                    "kind": "drum",
                    "map": map_key,
                    "map_name": DRUM_MAPS[map_key]["name"],
                    "name": "" if same_as else raw.strip(),
                    "pc": pc,
                    "program": pc - 1,
                    "lsb": 0,
                    "bank_msb": DRUM_MAPS[map_key]["msb"],
                    "bank_lsb": 0,
                    "same_as": _instrument_id("dcla", pc, 0) if same_as else None,
                    "keys": {},
                }
            continue

        # drum key table section
        if fields[0] == "PC#->":
            cur_pcs = [int(x) for x in fields[1:] if x.strip().isdigit()]
            continue
        if fields[0] == "Key#":
            cur_names = fields[1:]
            continue
        if _is_int(fields[0]) and cur_map is not None and cur_pcs:
            key = int(fields[0])
            if not 21 <= key <= 108:
                continue
            for j, pc in enumerate(cur_pcs):
                if j >= len(cur_names):
                    break
                if "same as Classical" in cur_names[j]:
                    continue  # keys come from the Classical table
                name = fields[j + 1].strip() if j + 1 < len(fields) else ""
                if name:
                    keys_by_map[cur_map][key] = keys_by_map[cur_map].get(key, {}) or {}
                    keys_by_map[cur_map][key][pc] = name

    classical_table = keys_by_map.get("dcla", {})
    # per set: map+pc -> keys
    for iid, s in sets.items():
        table = keys_by_map.get(s["map"], {})
        pc = s["pc"]
        keys = {k: names[pc] for k, names in sorted(table.items()) if pc in names}
        if s["same_as"] or not keys:
            keys = {k: names[pc] for k, names in sorted(classical_table.items()) if pc in names}
        s["keys"] = {str(k): v for k, v in keys.items()}

    resolved = []
    for iid in sorted(sets, key=lambda k: (DRUM_MAP_ORDER.index(sets[k]["map"]), sets[k]["pc"])):
        e = sets[iid]
        if e["same_as"]:
            src = sets.get(e["same_as"])
            if src:
                e["name"] = src["name"]
        resolved.append(e)
    return resolved


# ---------------------------------------------------------------- SD_wave.txt

# entries are "id<TAB>name" concatenated back-to-back; names are padded up to 12
# chars (sometimes less at line ends), so consume up to the next id or EOL.
_WAVE_ROW = re.compile(r"(\d{1,3})\t(.+?)(?=\d{1,3}\t|$)", re.MULTILINE)


def parse_waves(path: Path) -> list[dict]:
    text = "\n".join(_read_lines(path))
    waves = []
    for m in _WAVE_ROW.finditer(text):
        wid = int(m.group(1))
        name = m.group(2).strip()
        if 1 <= wid <= 999 and name:
            waves.append({"wave_id": wid, "name": name})
    # keep the last occurrence for duplicate ids, then sort
    uniq = {w["wave_id"]: w for w in waves}
    return [uniq[k] for k in sorted(uniq)]


# ---------------------------------------------------------------- build

def _rel(path: Path, out_path: Path) -> str:
    """Path relative to the project root (the parent of data/) when possible."""
    try:
        return path.resolve().relative_to(out_path.resolve().parent.parent).as_posix()
    except ValueError:
        return str(path)


def build_dictionary(instlist_dir: Path, out_path: Path,
                     ins_path: Path | None = None,
                     cubase_path: Path | None = None) -> dict:
    inst, _ = parse_instruments(instlist_dir / "SD_inst.txt")
    drums = parse_drums(instlist_dir / "SD_drum.txt")
    waves = parse_waves(instlist_dir / "SD_wave.txt")

    meta_sources = {
        "instruments": "SD80_INSTLIST/SD_inst.txt",
        "drums": "SD80_INSTLIST/SD_drum.txt",
        "waves": "SD80_INSTLIST/SD_wave.txt",
    }
    ins_report = None
    if ins_path is not None and ins_path.exists():
        from . import insfile
        ins = insfile.parse_ins(ins_path)
        report = insfile.cross_check(ins, inst, drums)
        # attach GM2-standard names as search aliases on the Classical-map slots
        for e in inst:
            if e["map"] == "cla":
                gm2_name = report["gm2_names"].get((e["program"], e["lsb"]))
                if gm2_name:
                    e["gm2_name"] = gm2_name
        # attach Roland .INS names as secondary aliases where they differ
        ins_names = {}
        for sec, p in ins["patches"].items():
            if sec.startswith(("GM2", "SD80 User")):
                continue
            for pc, name in p["names"].items():
                ins_names[(p["msb"], p["lsb"], pc)] = name
        for e in inst + drums:
            alt = ins_names.get((e["bank_msb"], e["bank_lsb"], e["program"]))
            if alt and alt.rstrip() != e["name"].rstrip():
                e["ins_alias"] = alt
        for d in drums:
            for sec, notes in ins["note_maps"].items():
                if sec.rstrip().lower() == d["name"].rstrip().lower():
                    alts = {n: v for n, v in sorted(notes.items())
                            if d["keys"].get(str(n), "").rstrip() != v.rstrip()}
                    if alts:
                        d["keys_alt"] = alts
                    break
        meta_sources["cakewalk_ins"] = _rel(ins_path, out_path)
        ins_report = {k: v for k, v in report.items() if k != "gm2_names"}
        ins_report["gm2_alias_count"] = len(report["gm2_names"])
        if cubase_path is not None and cubase_path.exists():
            cubase = insfile.parse_cubase_script(cubase_path)
            meta_sources["cubase_script"] = _rel(cubase_path, out_path)
            ins_report["cubase"] = insfile.cubase_cross_check(cubase, inst, drums)
        report_path = out_path.parent / "ins_validation.json"
        report_path.write_text(json.dumps(ins_report, ensure_ascii=False, indent=1),
                               encoding="utf-8")

    tonemeta.enrich(inst, drums)

    data = {
        "meta": {
            "schema_version": tonemeta.SCHEMA_VERSION,
            "device": "Roland SD-80 / SD-90 (Studio Canvas)",
            "mode": "Native mode (selection also valid in GM2 mode)",
            "selection": "CC0=bank MSB, CC32=LSB(variation), PC=program (PC listed 1-128 -> program = PC-1)",
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "sources": meta_sources,
            "counts": {
                "instruments": len(inst),
                "drum_sets": len(drums),
                "drum_keys": sum(len(d["keys"]) for d in drums),
                "waves": len(waves),
                "gm2_name_aliases": sum(1 for e in inst if e.get("gm2_name")),
            },
        },
        "maps": tonemeta.MAP_INFO,
        "drum_maps": tonemeta.DRUM_MAP_INFO,
        "instruments": inst,
        "drum_sets": drums,
        "waves": waves,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data


def main() -> None:
    from .cli import main as cli_main
    cli_main(["build-db"])


if __name__ == "__main__":
    main()
