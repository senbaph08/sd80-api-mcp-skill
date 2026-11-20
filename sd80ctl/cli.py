"""Command-line interface.

  py -m sd80ctl build-db      rebuild data/instruments.json from SD80_INSTLIST
  py -m sd80ctl ports         list MIDI outputs and SD-80 auto-detection
  py -m sd80ctl selftest      send an audible test sequence to the SD-80
  py -m sd80ctl serve         start the server (REST + MCP, default http://127.0.0.1:8760)
  py -m sd80ctl call TOOL ... run a tool on the running server (same arguments as the
                              skill script: key=value, @file.json)
  py -m sd80ctl install-skill copy the Claude skill to ~/.claude/skills/sd80 so it is
                              available in every project (--dest DIR, --url URL)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def cmd_build_db(_args: argparse.Namespace) -> None:
    from .parser import build_dictionary
    missing = [n for n in ("SD_inst.txt", "SD_drum.txt", "SD_wave.txt")
               if not (ROOT / "SD80_INSTLIST" / n).exists()]
    if missing:
        print("data/instruments.json ships ready to use - a rebuild is only needed after "
              "changing sd80ctl/tonemeta.py or the source lists.\n"
              f"To rebuild, put Roland's official SD-80/SD-90 lists ({', '.join(missing)}) in "
              f"{ROOT / 'SD80_INSTLIST'} and, for GM2 names, Roland's Cakewalk definition "
              f"SD-80.ins in {ROOT / 'cw_ins' / 'CW_SD80'}. See README.md.")
        sys.exit(1)
    if not (ROOT / "cw_ins" / "CW_SD80" / "SD-80.ins").exists():
        print("WARNING: cw_ins/CW_SD80/SD-80.ins not found - tones get no GM2 names, so "
              "search quality drops. See README.md.")
    data = build_dictionary(ROOT / "SD80_INSTLIST", ROOT / "data" / "instruments.json",
                            ROOT / "cw_ins" / "CW_SD80" / "SD-80.ins",
                            ROOT / "roland sd-90.txt")
    print(json.dumps(data["meta"]["counts"], indent=2))
    report = ROOT / "data" / "ins_validation.json"
    if report.exists():
        rep = json.loads(report.read_text(encoding="utf-8"))
        print(f".INS cross-check: names matched {rep['matched']}, diffs "
              f"{len(rep['mismatches'])} | drum notes matched {rep['drum_matched']}, "
              f"diffs {len(rep['drum_mismatches'])} | gm2 aliases {rep['gm2_alias_count']}")
        cub = rep.get("cubase")
        if cub:
            print(f"Cubase script check: {cub['matched']}/{cub['melodic_entries']} names "
                  f"matched, {len(cub['diffs'])} diffs, {cub['extra_slots']} extra slots | "
                  f"drum sets {cub['drum_set_matched']}/{cub['drum_sets']}")
    print("written: data/instruments.json")


def _make_controller():
    from .controller import Sd80Controller
    from .dictionary import InstrumentDB
    from .midi import MidiBackend
    return Sd80Controller(InstrumentDB(), MidiBackend())


def cmd_ports(_args: argparse.Namespace) -> None:
    from .midi import MidiBackend
    backend = MidiBackend()
    ports = backend.list_ports()
    print(f"{len(ports)} MIDI output port(s):")
    for i, name in enumerate(ports):
        print(f"  [{i}] {name}")
    print("SD-80 auto-detection (group A / group B):")
    for g, name in backend.detect_sd80().items():
        print(f"  {g}: {name}")


def cmd_selftest(args: argparse.Namespace) -> None:
    from . import sysex
    ctl = _make_controller()
    ports = ctl.backend.list_ports()
    if not ports:
        print("no MIDI output ports found"); sys.exit(1)
    if args.port_index is not None:
        opened = ctl.backend.open_port(index=args.port_index, group="A")
    else:
        auto = ctl.backend.open_sd80_auto()
        opened = auto.get("A") or ""
        if not opened:
            if not args.yes:
                print("no SD-80 detected. Use --port-index N (see: py -m sd80ctl ports) "
                      "or --yes to use the first port anyway.")
                sys.exit(2)
            opened = ctl.backend.open_port(index=0, group="A")
    print("output:", opened)

    print("1) Native On (switch to Native mode)")
    ctl.init("native")
    time.sleep(0.3)

    for iid, ch, label in (("cla-001-00", 1, "Classical Piano 1"),
                           ("enh-001-00", 1, "Enhanced SD Piano"),
                           ("sp1-019-00", 1, "Special1 SD Piano"),
                           ("con-005-01", 1, "Contemporary Fat Rhodes")):
        print(f"2) {label}  ({iid})")
        ctl.set_instrument("A", ch, iid)
        for note in (60, 64, 67):
            ctl.note_on("A", ch, note, 96)
        time.sleep(0.45)
        for note in (60, 64, 67):
            ctl.note_off("A", ch, note)
        time.sleep(0.25)

    print("3) drum set: Classical Standard Set on ch10")
    ctl.set_drum_set("A", 10, "dcla-001-00")
    for note in (36, 38, 42, 38):
        ctl.note_on("A", 10, note, 110)
        time.sleep(0.16)
        ctl.note_off("A", 10, note)
    time.sleep(0.3)
    ctl.stop()
    print("selftest done - if you heard the tones, the SD-80 is wired up correctly.")


SKILL_SRC = ROOT / ".claude" / "skills" / "sd80"


def cmd_call(args: argparse.Namespace) -> None:
    import runpy
    client = runpy.run_path(str(SKILL_SRC / "scripts" / "sd80.py"))
    sys.exit(client["main"]([args.tool, *args.arguments]))


def cmd_install_skill(args: argparse.Namespace) -> None:
    """Copy the skill out of the project and tell its script where the project
    and the server are (config.json next to the script)."""
    import shutil
    dest = Path(args.dest).expanduser() if args.dest else Path.home() / ".claude" / "skills" / "sd80"
    if dest.resolve() == SKILL_SRC.resolve():
        print("the skill already lives there:", dest)
        return
    if dest.exists():
        if not args.force:
            print(f"{dest} already exists - pass --force to replace it")
            sys.exit(1)
        shutil.rmtree(dest)
    shutil.copytree(SKILL_SRC, dest, ignore=shutil.ignore_patterns("__pycache__", "config.json"))
    config = {"url": args.url, "project_dir": str(ROOT)}
    (dest / "scripts" / "config.json").write_text(json.dumps(config, indent=1),
                                                  encoding="utf-8")
    print("installed:", dest)
    print("server url:", args.url, "| project:", ROOT)


LOOPBACK = ("127.0.0.1", "localhost", "::1")


def cmd_serve(args: argparse.Namespace) -> None:
    import os
    import uvicorn
    if args.host not in LOOPBACK and not os.environ.get("SD80_MCP_TOKEN")             and not args.insecure_no_token:
        print(f"refusing to listen on {args.host} without a token: anyone who can reach "
              "this PC could control the SD-80.\n"
              "Set SD80_MCP_TOKEN (clients send 'Authorization: Bearer <token>'), or pass "
              "--insecure-no-token if you really mean it.")
        sys.exit(2)
    uvicorn.run("sd80ctl.server:app", host=args.host, port=args.port, log_level="info")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="sd80ctl", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build-db").set_defaults(func=cmd_build_db)
    sub.add_parser("ports").set_defaults(func=cmd_ports)
    st = sub.add_parser("selftest")
    st.add_argument("--port-index", type=int, default=None)
    st.add_argument("--yes", action="store_true", help="use first port if SD-80 not found")
    st.set_defaults(func=cmd_selftest)
    sv = sub.add_parser("serve")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8760)
    sv.add_argument("--insecure-no-token", action="store_true",
                    help="allow a non-localhost --host without SD80_MCP_TOKEN")
    sv.set_defaults(func=cmd_serve)
    ca = sub.add_parser("call")
    ca.add_argument("tool")
    ca.add_argument("arguments", nargs="*")
    ca.set_defaults(func=cmd_call)
    ins = sub.add_parser("install-skill")
    ins.add_argument("--dest", default=None, help="target folder (default ~/.claude/skills/sd80)")
    ins.add_argument("--url", default="http://127.0.0.1:8760",
                     help="server address the installed skill should use")
    ins.add_argument("--force", action="store_true", help="replace an existing copy")
    ins.set_defaults(func=cmd_install_skill)
    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
