"""Shared singletons for the REST server and the MCP server.

Both frontends drive the same controller instance, so channel state,
songs and the MIDI connection are shared between them.
"""

from __future__ import annotations

from .controller import Sd80Controller
from .dictionary import InstrumentDB
from .midi import MidiBackend
from .song import SongStore
from .tools import Toolbox

db = InstrumentDB()
backend = MidiBackend()
ctl = Sd80Controller(db, backend)
store = SongStore()
toolbox = Toolbox(ctl, db, backend, store)
