"""HTTP front end for controlling a Roland SD-80 from an LLM.

Run:  py -m sd80ctl serve --port 8760
MCP:  Streamable HTTP at /mcp (stateless; optional bearer token via the
      SD80_MCP_TOKEN environment variable)
REST: POST /tools/{name} runs the same tools as MCP with the same JSON
      arguments (GET /tools lists them). The fine-grained endpoints below
      (/channels/..., /midi/...) remain for scripts; OpenAPI at /docs.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field, ValidationError

from . import __version__, sysex
from .controller import GROUPS, Sd80Error
from .mcp_server import build_http_app
from .runtime import backend, ctl, db, store, toolbox
from .song import SongError, SongSpec, compile_song
from .tools import ToolFailure, Toolbox

mcp_http_app, mcp_server = build_http_app()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not backend.connected():
        try:
            if any(backend.detect_sd80().values()):
                ctl.init("native")
        except Exception:
            pass  # stay disconnected; sd80_init / POST /midi/port can connect later
    async with mcp_server.session_manager.run():
        yield
    ctl.stop()


app = FastAPI(
    title="SD-80 Control API",
    description=(
        "LLM-friendly control of the Roland SD-80 Studio Canvas: search 1,280 tones by "
        "what they are, pick ready-made line-ups, and play songs written in a compact "
        "text notation. The same tools are served over MCP (Streamable HTTP) at /mcp "
        "and over REST at POST /tools/{name}."
    ),
    version=__version__,
    lifespan=lifespan,
)
# Browsers may only call the API from origins listed in SD80_CORS_ORIGINS
# (comma separated). MCP clients and scripts do not need CORS at all.
_cors = [o.strip() for o in os.environ.get("SD80_CORS_ORIGINS", "").split(",") if o.strip()]
if _cors:
    app.add_middleware(CORSMiddleware, allow_origins=_cors, allow_methods=["*"],
                       allow_headers=["*"])

_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
_PUBLIC_PATHS = {"/health"}


def _host_name(host_header: str) -> str:
    """'localhost:8760' -> 'localhost', '[::1]:8760' -> '[::1]'."""
    host = host_header.strip().lower()
    if host.startswith("["):
        return host[:host.index("]") + 1] if "]" in host else host
    return host.split(":", 1)[0]


def _host_allowed(host_header: str) -> bool:
    host = _host_name(host_header)
    extra = {h.strip().lower() for h in os.environ.get("SD80_ALLOWED_HOSTS", "").split(",")
             if h.strip()}
    return host in _LOCAL_HOSTS or host in extra


@app.middleware("http")
async def access_guard(request: Request, call_next):
    """Who may talk to the instrument.

    * SD80_MCP_TOKEN set: every endpoint except /health needs
      "Authorization: Bearer <token>" (required when listening beyond localhost).
    * No token: only requests addressed to localhost are served, which stops
      web pages from reaching the server through DNS rebinding. Extra host
      names can be allowed with SD80_ALLOWED_HOSTS.
    """
    if request.url.path in _PUBLIC_PATHS:
        return await call_next(request)
    token = os.environ.get("SD80_MCP_TOKEN")
    if token:
        if request.headers.get("authorization", "") != f"Bearer {token}":
            return JSONResponse({"error": "unauthorized: send 'Authorization: Bearer "
                                          "<SD80_MCP_TOKEN>'"}, status_code=401)
    elif not _host_allowed(request.headers.get("host", "")):
        return JSONResponse({"error": "forbidden host: without SD80_MCP_TOKEN the server "
                                      "only answers requests to localhost"}, status_code=403)
    return await call_next(request)


def http_error(e: Exception, code: int = 400) -> HTTPException:
    return HTTPException(status_code=code, detail=str(e))


# ---------------------------------------------------------------- schemas

class PortSelect(BaseModel):
    index: int | None = Field(None, description="port index from GET /midi/ports")
    name: str | None = Field(None, description="exact port name")
    group: str = Field("A", description="part group A or B (USB OUT 1 / OUT 2)")


class InitRequest(BaseModel):
    mode: str = Field("native", description="native | gm2 | gs | xg (SysEx mode switch)")


class InstrumentRequest(BaseModel):
    instrument_id: str = Field(..., examples=["sol-001-00"],
                               description="from GET /instruments/search")
    group: str = Field("A", description="A (default) or B")


class ControlRequest(BaseModel):
    controller: int = Field(..., ge=0, le=127)
    value: int = Field(..., ge=0, le=127)
    group: str = "A"


class ValueRequest(BaseModel):
    value: int = Field(..., ge=0, le=127)
    group: str = "A"


class NoteRequest(BaseModel):
    note: int = Field(..., ge=0, le=127)
    velocity: int = Field(100, ge=1, le=127)
    group: str = "A"


class TimedNoteRequest(NoteRequest):
    duration_ms: int = Field(500, ge=20, le=10000)


class PhraseNote(BaseModel):
    note: int = Field(..., ge=0, le=127)
    velocity: int = Field(100, ge=1, le=127)
    start_beats: float = Field(0, ge=0)
    dur_beats: float = Field(1, gt=0)


class PhraseRequest(BaseModel):
    notes: list[PhraseNote]
    bpm: float = Field(120, ge=20, le=300)
    group: str = "A"


class RawCC(BaseModel):
    channel: int = Field(..., ge=1, le=16)
    controller: int = Field(..., ge=0, le=127)
    value: int = Field(..., ge=0, le=127)
    group: str = "A"


class RawProgram(BaseModel):
    channel: int = Field(..., ge=1, le=16)
    msb: int = Field(..., ge=0, le=127)
    lsb: int = Field(0, ge=0, le=127)
    program: int = Field(..., ge=0, le=127, description="0-127 (= listed PC - 1)")
    group: str = "A"


class RawSysex(BaseModel):
    hex: str | None = Field(None, description="e.g. 'F0 41 10 00 48 12 ... F7'")
    dt1: dict | None = Field(
        None,
        description="{'address':[64,0,4,0],'data':[100],'model':'gs'|'sd80'} - "
                    "Roland DT1 with automatic checksum")


# ---------------------------------------------------------------- tools (same as MCP)

def _tool_catalog() -> list[dict]:
    out = []
    for tool in mcp_server._tool_manager.list_tools():  # noqa: SLF001 - SDK has no public getter
        out.append({"name": tool.name, "description": tool.description,
                    "parameters": tool.parameters})
    return out


@app.get("/tools", tags=["tools"])
def list_tools(names_only: bool = Query(False)) -> Any:
    """The LLM-facing tools (identical to the MCP tools) with their JSON schemas."""
    if names_only:
        return {"tools": list(Toolbox.TOOL_NAMES)}
    try:
        return {"tools": _tool_catalog()}
    except Exception:  # SDK internals moved: fall back to docstrings
        return {"tools": [{"name": n, "description": getattr(toolbox, n).__doc__}
                          for n in Toolbox.TOOL_NAMES]}


@app.post("/tools/{name}", tags=["tools"])
def call_tool(name: str, arguments: dict | None = Body(None)) -> Any:
    """Run a tool with the same JSON arguments an MCP client would send.
    Errors come back as HTTP 400 {"error": "..."} with a fix-it message."""
    try:
        result = toolbox.call(name, arguments or {})
    except ToolFailure as e:
        return JSONResponse({"error": str(e)}, status_code=404 if "unknown tool" in str(e) else 400)
    if isinstance(result, str):
        return PlainTextResponse(result)
    return result


# ---------------------------------------------------------------- root/meta

@app.get("/", tags=["meta"])
def root() -> dict:
    return {
        "name": "SD-80 Control API",
        "version": __version__,
        "docs": "/docs",
        "workflow": [
            "1. POST /tools/sd80_status",
            "2. POST /tools/suggest_palette {\"style\":\"jazz\"}  or  "
            "/tools/search_instruments {\"query\":\"tenor sax\",\"role\":\"solo\"}",
            "3. POST /tools/play_song {\"song\": {...}}  or  /tools/play_notes",
            "4. POST /tools/audition_instruments, /tools/rate_instrument, /tools/stop_playback",
        ],
        "tools": list(Toolbox.TOOL_NAMES),
        "guide": "POST /tools/sd80_guide {\"topic\":\"overview\"}",
        "mcp": {
            "endpoint": "/mcp",
            "transport": "streamable-http (stateless)",
            "auth": "optional Bearer token via SD80_MCP_TOKEN env",
        },
        "low_level": {
            "midi": ["GET /midi/ports", "POST /midi/probe", "POST /midi/port",
                     "POST /midi/cc", "POST /midi/program", "POST /midi/sysex"],
            "device": ["POST /sd80/init", "GET /state"],
            "dictionary": ["GET /instruments/search", "GET /instruments/{instrument_id}",
                           "GET /categories", "GET /waves/search"],
            "channels": ["GET /channels", "POST /channels/{ch}/instrument",
                         "POST /channels/{ch}/drum", "POST /channels/{ch}/control",
                         "POST /channels/{ch}/volume|pan|expression|reverb|chorus|sustain",
                         "POST /channels/{ch}/note_on|note_off|note|phrase"],
            "songs": ["POST /songs", "GET /songs", "GET /songs/{id}",
                      "POST /songs/{id}/play", "POST /transport/stop", "GET /transport"],
        },
    }


@app.get("/health", tags=["meta"])
def health() -> dict:
    return {
        "status": "ok",
        "version": __version__,
        "mode": ctl.mode,
        "midi_connected": backend.connected(),
        "midi_ports": backend.port_names,
        "dictionary_counts": db.counts,
    }


@app.get("/categories", tags=["dictionary"])
def categories() -> list[dict]:
    return db.categories()


# ---------------------------------------------------------------- midi ports

@app.get("/midi/ports", tags=["midi"])
def midi_ports() -> dict:
    return toolbox.list_midi_ports()


@app.post("/midi/probe", tags=["midi"])
def midi_probe() -> dict:
    """Send a Universal Identity Request on every output port and report which
    port (if any) is answered by a Roland device - use this to locate an SD-80
    that is not visible under its own name (e.g. wired via a MIDI interface)."""
    try:
        results = backend.probe_identity()
        roland = [r for r in results if r["answered"]
                  and any(p.get("is_roland") for p in r["replies"])]
        return {"results": results,
                "roland_ports": [r["out_name"] for r in roland],
                "hint": ("open a Roland port with POST /midi/port"
                         if roland else
                         "no Roland reply - is the SD-80 powered on and wired to a "
                         "MIDI OUT? You can still open any port explicitly with "
                         "POST /midi/port")}
    except (RuntimeError, ValueError) as e:
        raise http_error(e, 400)


@app.post("/midi/port", tags=["midi"])
def select_port(req: PortSelect) -> dict:
    try:
        if str(req.group).upper() not in GROUPS:
            raise ValueError("group must be A or B")
        name = backend.open_port(name=req.name, index=req.index,
                                 group=str(req.group).upper())
        return {"opened": name, "group": req.group.upper(), "open_ports": backend.port_names}
    except (ValueError, RuntimeError) as e:
        raise http_error(e, 400)


# ---------------------------------------------------------------- device

@app.post("/sd80/init", tags=["device"])
def sd80_init(req: InitRequest) -> dict:
    try:
        return ctl.init(req.mode)
    except ValueError as e:
        raise http_error(e)


@app.get("/state", tags=["device"])
def state(all_channels: bool = Query(False)) -> dict:
    return ctl.snapshot(all_channels=all_channels)


# ---------------------------------------------------------------- dictionary

@app.get("/instruments/search", tags=["dictionary"])
def instrument_search(
    q: str = Query("", description="what you want, e.g. 'tenor sax', 'warm pad', 'エレピ'"),
    role: str | None = Query(None, description="solo | ensemble | realistic | effect"),
    category: str | None = Query(None, description="e.g. Piano, Bass, Drum Kit"),
    map_key: str | None = Query(None, description="cla|con|sol|enh|sp1|sp2|dcla|dcon|dsol|denh"),
    kind: str = Query("any", description="any | inst | drum | drum_key"),
    limit: int = Query(12, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> dict:
    try:
        return db.search(q=q, category=category, map_key=map_key, kind=kind,
                         limit=limit, offset=offset, role=role)
    except ValueError as e:
        raise http_error(e)


@app.get("/instruments/{instrument_id}", tags=["dictionary"])
def instrument_detail(instrument_id: str,
                      key_query: str | None = Query(None, description="filter drum keys")) -> dict:
    try:
        return toolbox.get_instrument(instrument_id, key_query)
    except ToolFailure as e:
        raise http_error(e, 404)


@app.get("/waves/search", tags=["dictionary"])
def wave_search(q: str = "", limit: int = Query(50, ge=1, le=200)) -> dict:
    return {"total": len(db.waves), "items": db.search_waves(q, limit)}


# ---------------------------------------------------------------- channels

def _group(value: str) -> str:
    g = str(value).upper()
    if g not in GROUPS:
        raise Sd80Error("group must be A or B")
    return g


@app.get("/channels", tags=["channels"])
def channels() -> dict:
    snap = ctl.snapshot(all_channels=True)
    return {"mode": snap["mode"], "groups": snap["channels"]}


@app.post("/channels/{channel}/instrument", tags=["channels"])
def set_instrument(channel: int, req: InstrumentRequest) -> dict:
    try:
        return ctl.set_instrument(_group(req.group), channel, req.instrument_id)
    except Sd80Error as e:
        raise http_error(e, 404 if "unknown instrument" in str(e) else 400)


@app.post("/channels/{channel}/drum", tags=["channels"])
def set_drum(channel: int, req: InstrumentRequest) -> dict:
    try:
        return ctl.set_drum_set(_group(req.group), channel, req.instrument_id)
    except Sd80Error as e:
        raise http_error(e, 404 if "unknown instrument" in str(e) else 400)


@app.post("/channels/{channel}/control", tags=["channels"])
def channel_control(channel: int, req: ControlRequest) -> dict:
    try:
        return ctl.control_change(_group(req.group), channel, req.controller, req.value)
    except Sd80Error as e:
        raise http_error(e)


for _name, _cc in (("volume", 7), ("pan", 10), ("expression", 11),
                   ("reverb", 91), ("chorus", 93), ("sustain", 64)):
    def _make(cc: int, name: str):
        def endpoint(channel: int, req: ValueRequest) -> dict:
            try:
                return ctl.control_change(_group(req.group), channel, cc, req.value)
            except Sd80Error as e:
                raise http_error(e)
        endpoint.__name__ = f"channel_{name}"
        endpoint.__doc__ = f"Set CC{cc} ({name}) on a channel."
        return endpoint
    app.post(f"/channels/{{channel}}/{_name}", tags=["channels"])(_make(_cc, _name))


@app.post("/channels/{channel}/note_on", tags=["channels"])
def note_on(channel: int, req: NoteRequest) -> dict:
    try:
        return ctl.note_on(_group(req.group), channel, req.note, req.velocity)
    except Sd80Error as e:
        raise http_error(e)


@app.post("/channels/{channel}/note_off", tags=["channels"])
def note_off(channel: int, req: NoteRequest) -> dict:
    try:
        return ctl.note_off(_group(req.group), channel, req.note)
    except Sd80Error as e:
        raise http_error(e)


@app.post("/channels/{channel}/note", tags=["channels"])
def note_one_shot(channel: int, req: TimedNoteRequest) -> dict:
    try:
        return ctl.note(_group(req.group), channel, req.note, req.velocity, req.duration_ms)
    except Sd80Error as e:
        raise http_error(e)


@app.post("/channels/{channel}/phrase", tags=["channels"])
def play_phrase(channel: int, req: PhraseRequest) -> dict:
    try:
        return ctl.play_phrase(_group(req.group), channel,
                               [n.model_dump() for n in req.notes], req.bpm)
    except Sd80Error as e:
        raise http_error(e)


# ---------------------------------------------------------------- songs

@app.post("/songs", tags=["songs"])
def create_song(spec: SongSpec) -> dict:
    """Validate and save a song without playing it (see POST /songs/{id}/play)."""
    try:
        compiled = compile_song(spec, db, ctl.channel_state)
    except (SongError, ValidationError) as e:
        raise http_error(e)
    return {"id": store.save(spec), "summary": compiled.summary,
            "warnings": compiled.warnings}


@app.get("/songs", tags=["songs"])
def list_songs() -> dict:
    return {"songs": store.list()}


@app.get("/songs/{song_id}", tags=["songs"])
def get_song(song_id: str) -> dict:
    try:
        return toolbox.get_song(song_id)
    except ToolFailure as e:
        raise http_error(e, 404)


@app.post("/songs/{song_id}/play", tags=["songs"])
def play_song(song_id: str, start_bar: int = Query(1, ge=1),
              loops: int = Query(1, ge=1, le=64)) -> dict:
    try:
        return toolbox.play_song(song_id=song_id, start_bar=start_bar, loops=loops)
    except ToolFailure as e:
        raise http_error(e, 404 if "unknown song" in str(e) else 400)


@app.post("/transport/stop", tags=["songs"])
def transport_stop() -> dict:
    return ctl.stop()


@app.get("/transport", tags=["songs"])
def transport() -> dict:
    return ctl.transport()


# ---------------------------------------------------------------- raw escape hatches

@app.post("/midi/cc", tags=["midi"])
def raw_cc(req: RawCC) -> dict:
    try:
        return ctl.control_change(_group(req.group), req.channel, req.controller, req.value,
                                  record=False)
    except Sd80Error as e:
        raise http_error(e)


@app.post("/midi/program", tags=["midi"])
def raw_program(req: RawProgram) -> dict:
    try:
        g = _group(req.group)
        ch = req.channel - 1
        sent = (backend.send([0xB0 | ch, 0, req.msb], g)
                and backend.send([0xB0 | ch, 32, req.lsb], g)
                and backend.send([0xC0 | ch, req.program], g))
        return {"sent": sent, "messages": [
            sysex.hex_list([0xB0 | ch, 0, req.msb]),
            sysex.hex_list([0xB0 | ch, 32, req.lsb]),
            sysex.hex_list([0xC0 | ch, req.program])]}
    except Sd80Error as e:
        raise http_error(e)


@app.post("/midi/sysex", tags=["midi"])
def raw_sysex(req: RawSysex) -> dict:
    try:
        if req.dt1:
            model = sysex.MODEL_GS if req.dt1.get("model", "gs") == "gs" else sysex.MODEL_SD80
            msg = sysex.dt1(model, [int(a) for a in req.dt1["address"]],
                            [int(d) for d in req.dt1["data"]], ctl.device_id)
        elif req.hex:
            msg = sysex.parse_hex(req.hex)
        else:
            raise ValueError("provide 'hex' or 'dt1'")
        if not msg or msg[0] != 0xF0 or msg[-1] != 0xF7:
            raise ValueError("message must start with F0 and end with F7")
        sent = backend.send(msg, "A")
        if not sent and backend.port_names.get("B"):
            sent = backend.send(msg, "B")
        return {"sent": sent, "message": sysex.hex_list(msg)}
    except (ValueError, KeyError, TypeError) as e:
        raise http_error(e)


# ---------------------------------------------------------------- MCP (Streamable HTTP)
# Mounted last so the REST routes above keep precedence.
app.mount("/", mcp_http_app)
