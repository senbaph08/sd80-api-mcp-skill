#!/usr/bin/env python3
"""Command-line client for the SD-80 Control API (same tools as the MCP server).

    python sd80.py <tool> [key=value ...] [@args.json] [-]
    python sd80.py tools          list the tools
    python sd80.py health         is the server up, is the SD-80 connected?
    python sd80.py start          start the server in the background (local project only)

Arguments
    key=value     value is parsed as JSON when possible, otherwise taken as text:
                  query="tenor sax" role=solo limit=5 instrument_ids='["sol-067-00","con-067-00"]'
    @file.json    a JSON object of arguments (best for songs: no shell quoting).
                  For play_song a file that is the song itself is wrapped as {"song": ...}.
    -             read the JSON arguments from stdin

Environment
    SD80_URL          server address (default http://127.0.0.1:8760, or config.json)
    SD80_MCP_TOKEN    bearer token, if the server requires one

Exit code 0 on success, 1 when the tool reports an error, 2 when the server
cannot be reached. Only the Python standard library is used.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_URL = "http://127.0.0.1:8760"


def _config() -> dict:
    try:
        return json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def base_url() -> str:
    return (os.environ.get("SD80_URL") or _config().get("url") or DEFAULT_URL).rstrip("/")


def project_dir() -> Path | None:
    """The sd80ctl project: from config.json (installed skill) or by walking up
    from <project>/.claude/skills/sd80/scripts."""
    candidates = [_config().get("project_dir"), HERE.parents[3] if len(HERE.parents) > 3 else None]
    for c in candidates:
        if c and (Path(c) / "sd80ctl" / "__init__.py").exists():
            return Path(c)
    return None


def request(method: str, path: str, payload: dict | None = None, timeout: float = 30):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(base_url() + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    token = os.environ.get("SD80_MCP_TOKEN") or _config().get("token")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8")
        if "json" in resp.headers.get("Content-Type", ""):
            return json.loads(body)
        return body


def render(obj) -> str:
    """One line per top-level key and per list row - compact but readable."""
    def flat(o) -> str:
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


def parse_args(tool: str, argv: list[str]) -> dict:
    args: dict = {}
    for a in argv:
        if a == "-":
            loaded = json.loads(sys.stdin.read())
        elif a.startswith("@"):
            loaded = json.loads(Path(a[1:]).read_text(encoding="utf-8-sig"))
        elif "=" in a:
            key, _, raw = a.partition("=")
            try:
                value = json.loads(raw)
            except ValueError:
                value = raw
            args[key.strip()] = value
            continue
        else:
            raise SystemExit(f"cannot read argument {a!r}: use key=value, @file.json or -")
        if not isinstance(loaded, dict):
            raise SystemExit("the JSON arguments must be an object")
        if tool == "play_song" and "tracks" in loaded and "song" not in loaded:
            loaded = {"song": loaded}
        args.update(loaded)
    return args


def unreachable(err: Exception) -> int:
    print(f"ERROR: cannot reach the SD-80 server at {base_url()} ({err}).")
    proj = project_dir()
    if proj:
        print(f"Start it with:  python {Path(__file__).name} start   "
              f"(runs 'py -m sd80ctl serve' in {proj})")
    else:
        print("Start it on the PC the SD-80 is connected to (start_server.bat), or set "
              "SD80_URL to its address, e.g. http://100.x.y.z:8760")
    return 2


def start_server() -> int:
    try:
        health = request("GET", "/health", timeout=2)
        print("already running:", render(health))
        return 0
    except (urllib.error.URLError, OSError):
        pass
    proj = project_dir()
    if not proj:
        print("ERROR: project folder not found - start the server by hand (start_server.bat) "
              "on the PC with the SD-80.")
        return 2
    exe = "py" if sys.platform == "win32" else sys.executable
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "DETACHED_PROCESS", 0)
    log = open(proj / "data" / "server.log", "ab")  # noqa: SIM115 - handed to the child
    subprocess.Popen([exe, "-m", "sd80ctl", "serve"], cwd=proj, stdout=log, stderr=log,
                     stdin=subprocess.DEVNULL, creationflags=flags)
    for _ in range(40):
        time.sleep(0.5)
        try:
            health = request("GET", "/health", timeout=2)
            print("started:", render(health))
            if not health.get("midi_connected"):
                print("WARNING: the SD-80 was not found - check power / USB, then run: "
                      "sd80_init")
            return 0
        except (urllib.error.URLError, OSError):
            continue
    print(f"ERROR: the server did not come up; see {proj / 'data' / 'server.log'}")
    return 2


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    tool, rest = argv[0], argv[1:]
    try:
        if tool == "start":
            return start_server()
        if tool == "health":
            print(render(request("GET", "/health")))
            return 0
        if tool == "tools":
            for t in request("GET", "/tools")["tools"]:
                text = " ".join((t.get("description") or "").split())
                first = text.split(". ")[0].split(" - ")[0].split(": ")[0].rstrip(".")
                print(f"{t['name']:22s} {first[:100]}")
            return 0
        result = request("POST", f"/tools/{tool}", parse_args(tool, rest))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            detail = json.loads(body)
            msg = detail.get("error") or detail.get("detail") or body
        except ValueError:
            msg = body
        print(f"ERROR: {msg if isinstance(msg, str) else json.dumps(msg, ensure_ascii=False)}")
        return 1
    except (urllib.error.URLError, OSError) as e:
        return unreachable(e)
    except ValueError as e:
        print(f"ERROR: bad JSON arguments: {e}")
        return 1
    print(render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
