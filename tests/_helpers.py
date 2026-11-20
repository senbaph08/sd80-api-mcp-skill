"""Shared test fixtures: a fake MIDI port and a fully wired Toolbox that never
touches real hardware or the project's data files."""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sd80ctl.controller import Sd80Controller  # noqa: E402
from sd80ctl.dictionary import InstrumentDB  # noqa: E402
from sd80ctl.midi import MidiBackend  # noqa: E402
from sd80ctl.song import SongStore  # noqa: E402
from sd80ctl.tools import Toolbox  # noqa: E402


class FakePort:
    """Records every message with a timestamp instead of sending it."""

    def __init__(self) -> None:
        self.log: list[tuple[float, list[int]]] = []

    def send_message(self, message) -> None:
        self.log.append((time.perf_counter(), list(message)))

    def close_port(self) -> None:
        pass

    @property
    def messages(self) -> list[list[int]]:
        return [m for _, m in self.log]

    def clear(self) -> None:
        self.log.clear()


class Rig:
    """db + backend + controller + toolbox on a fake port, in a temp folder."""

    def __init__(self, connected: bool = True) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="sd80test-"))
        self.db = InstrumentDB(notes_path=self.tmp / "notes.json")
        self.backend = MidiBackend()
        self.port = FakePort()
        if connected:
            self.backend.attach(self.port, "fake SD-80", "A")
        self.ctl = Sd80Controller(self.db, self.backend)
        self.store = SongStore(self.tmp / "songs")
        self.tools = Toolbox(self.ctl, self.db, self.backend, self.store)

    def close(self) -> None:
        self.ctl.close()

    def wait_idle(self, timeout: float = 5.0) -> None:
        """Block until the scheduler has sent everything that was queued."""
        end = time.time() + timeout
        while time.time() < end:
            with self.ctl._lock:  # noqa: SLF001 - test helper
                if not self.ctl._heap:  # noqa: SLF001
                    return
            time.sleep(0.01)
        raise AssertionError("scheduler did not drain in time")


DEMO_SONG = {
    "name": "Demo Tune", "bpm": 300,
    "tracks": [
        {"name": "piano", "channel": 1, "instrument_id": "sol-001-00", "volume": 96},
        {"name": "bass", "channel": 2, "instrument_id": "sol-033-00"},
        {"name": "drums", "channel": 10, "instrument_id": "dsol-001-00"}],
    "sections": {"A": {"bars": 2, "parts": {
        "piano": "C4+E4+G4:2 F4+A4+C5:2 | G3+B3+D4:2 C4+E4+G4:2",
        "bass": "C2:2 F2:2 | G2:2 C2:2",
        "drums": {"kick": "x.......x.x.....", "snare": "....x.......x...",
                  "chh": "x.x.x.x.x.x.x.x."}}}},
    "arrangement": ["A", "A"],
}
