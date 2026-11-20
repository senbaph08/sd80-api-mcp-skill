"""MCP server exposing the SD-80 tools (Streamable HTTP).

Mounted into the FastAPI app (see server.py) at /mcp. The tools themselves
live in tools.py and are shared with the REST endpoint POST /tools/{name},
so MCP clients, REST clients and the Claude skill all behave identically.

Transport notes:
- Streamable HTTP, stateless mode (no session id required) - simple to reach
  from other machines, e.g. over Tailscale: http://<host>:8760/mcp
- Optional bearer token: set the SD80_MCP_TOKEN environment variable and send
  "Authorization: Bearer <token>".
"""

from __future__ import annotations

import functools

from . import __version__
from .runtime import toolbox
from .tools import GUIDE_TOPICS, ToolFailure, Toolbox, render

INSTRUCTIONS = """\
Play music on a Roland SD-80 Studio Canvas synthesizer (1,280 tones, 36 drum sets).
You cannot hear the result - the user can - so choose tones deliberately and ask.

Workflow
1. sd80_status - is the instrument connected, what is set up, which tones the
   user rated before.
2. Choose tones: suggest_palette(style) for a ready line-up, search_instruments
   (query, role) for single tones, get_instrument for alternatives and ranges.
   Never invent instrument_ids.
3. play_song (tracks + notation, validated first) or play_notes for one phrase.
   Read the returned warnings and fix them.
4. Let the user judge: audition_instruments compares candidates; store the
   verdict with rate_instrument. stop_playback silences everything.

Tone rules
- Same instrument, four sound sets: cla Classical (blends in a mix),
  con Contemporary (realistic), sol Solo (featured / stereo), enh Enhanced
  (designed with a multi-effect). sp1 / sp2 Special: showcase tones, mostly MFX.
- MFX tones (enh / sp1 / sp2) only sound as designed on channels 1-3 - at most
  three per song. Everywhere else use con / sol.
- Channel 10 is drums; an instrument_id starting with d is a drum set.

Notation: "C4:1 E4:0.5 G4:0.5 | C4+E4+G4:2 R:2" - pitch:beats, C4 = middle C,
+ chord, R rest, | bar line (checked), @velocity. Drums: grid
{"kick":"x...x...x...x...","snare":"....x.......x..."} or names (kick:1).
sd80_guide(topic) has the full manual: overview, tones, notation, arranging,
troubleshooting.
"""


def _as_text_tool(fn):
    """Run a Toolbox method, render the result compactly and turn expected
    failures into MCP tool errors the model can read and act on."""
    from mcp.server.mcpserver.exceptions import ToolError

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return render(fn(*args, **kwargs))
        except ToolFailure as e:
            raise ToolError(str(e)) from None

    return wrapper


def build_mcp_server(tools: Toolbox | None = None):
    from mcp.server.mcpserver import MCPServer
    from mcp_types import ToolAnnotations

    tools = tools or toolbox
    mcp = MCPServer(name="sd80", version=__version__, instructions=INSTRUCTIONS)

    for name in Toolbox.TOOL_NAMES:
        read_only = name in Toolbox.READ_ONLY
        mcp.tool(
            name=name,
            structured_output=False,
            annotations=ToolAnnotations(readOnlyHint=read_only, destructiveHint=False,
                                        openWorldHint=False),
        )(_as_text_tool(getattr(tools, name)))

    def _guide_reader(topic: str):
        def read() -> str:
            return tools.sd80_guide(topic)
        return read

    for topic in GUIDE_TOPICS:
        mcp.resource(f"sd80://guide/{topic}", name=f"sd80-guide-{topic}",
                     description=f"SD-80 manual: {topic}",
                     mime_type="text/markdown")(_guide_reader(topic))

    return mcp


def build_http_app():
    """Streamable HTTP ASGI app for mounting into FastAPI at /mcp."""
    from mcp.server.transport_security import TransportSecuritySettings

    mcp = build_mcp_server()
    # Disable the SDK's auto Host-header check (it only allows 127.0.0.1, which
    # would reject Tailscale/LAN clients with 421). Protect /mcp with
    # SD80_MCP_TOKEN (see server.py) when exposing it beyond localhost.
    app = mcp.streamable_http_app(
        stateless_http=True,
        json_response=False,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    return app, mcp
