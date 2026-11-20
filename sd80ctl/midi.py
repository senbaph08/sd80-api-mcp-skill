"""MIDI output backend (python-rtmidi) with SD-80 auto-detection.

The SD-80 exposes two USB output ports. Per the Owner's Manual (p.19),
USB MIDI OUT 1 addresses Part group A (A01-A16, MIDI channels 1-16) and
USB MIDI OUT 2 addresses Part group B (B01-B16, channels 1-16).
"""

from __future__ import annotations

import re
import threading
import time

try:
    import rtmidi
except ImportError:  # pragma: no cover - dependency missing
    rtmidi = None

_GROUP_PATTERNS = {
    "A": re.compile(r"out\s*1|out\s*A\b", re.IGNORECASE),
    "B": re.compile(r"out\s*2|out\s*B\b", re.IGNORECASE),
}
_DEVICE_PATTERN = re.compile(r"SD-?8[08]|SD-?90|EDIROL", re.IGNORECASE)


class MidiBackend:
    """Owns one or two open MIDI output ports and sends raw messages.

    If no device/port is available the backend enters "virtual" mode:
    sends are dropped (with a warning flag) so the API stays usable.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ports: dict[str, object] = {}   # group A/B -> rtmidi.MidiOut
        self._port_names: dict[str, str] = {}
        self.virtual = True  # no port open yet -> sends are dropped

    # ---------------------------------------------------------------- ports

    def list_ports(self) -> list[str]:
        if rtmidi is None:
            return []
        out = rtmidi.MidiOut()
        try:
            return list(out.get_ports())
        finally:
            del out

    def detect_sd80(self) -> dict[str, str | None]:
        """Find SD-80/SD-90 ports by name; returns {'A': name-or-None, 'B': ...}.

        Handles both driver modes:
          vendor driver  : "EDIROL SD-80 MIDI OUT 1" / "... MIDI OUT 2"
          GENERIC mode   : "EDIROL SD-80" (OUT 1), "MIDIOUT2 (EDIROL SD-80)" ...
        Ports 3/4 are editor/bulk-transfer ports and are ignored.
        No fallback: if the device is not visible, select a port explicitly.
        """
        ports = self.list_ports()
        found: dict[str, str | None] = {"A": None, "B": None}
        for p in ports:
            pl = p.lower()
            if not _DEVICE_PATTERN.search(p):
                continue
            if re.search(r"midi\s*out\s*[34]\b", pl) or "midiout3" in pl or "midiout4" in pl:
                continue
            if re.search(r"midi\s*out\s*2\b", pl) or "midiout2" in pl:
                if found["B"] is None:
                    found["B"] = p
            elif found["A"] is None:
                found["A"] = p
        return found

    def open_port(self, name: str | None = None, index: int | None = None,
                  group: str = "A") -> str:
        """Open an output port for a part group (A or B)."""
        if rtmidi is None:
            raise RuntimeError("python-rtmidi is not installed")
        if group not in ("A", "B"):
            raise ValueError("group must be 'A' or 'B'")
        ports = self.list_ports()
        if not ports:
            raise RuntimeError("no MIDI output ports found on this system")
        if name is not None:
            matches = [p for p in ports if p == name or p.strip() == name.strip()]
            if not matches:
                raise ValueError(f"port {name!r} not found; available: {ports}")
            chosen = matches[0]
        elif index is not None:
            if not 0 <= index < len(ports):
                raise ValueError(f"port index {index} out of range 0..{len(ports) - 1}")
            chosen = ports[index]
        else:
            raise ValueError("provide 'name' or 'index'")
        with self._lock:
            old = self._ports.get(group)
            if old is not None:
                old.close_port()
            midi = rtmidi.MidiOut()
            midi.open_port(ports.index(chosen))
            self._ports[group] = midi
            self._port_names[group] = chosen
            self.virtual = False
        return chosen

    def attach(self, port: object, name: str, group: str = "A") -> None:
        """Use an already-open port object (anything with send_message) - for tests."""
        with self._lock:
            self._ports[group] = port
            self._port_names[group] = name
            self.virtual = False

    def open_sd80_auto(self) -> dict[str, str | None]:
        """Open the auto-detected SD-80 port(s); returns what was opened."""
        found = self.detect_sd80()
        opened: dict[str, str | None] = {}
        for group in ("A", "B"):
            name = found[group]
            if name:
                try:
                    opened[group] = self.open_port(name=name, group=group)
                except Exception:
                    opened[group] = None
            else:
                opened[group] = None
        return opened

    def close(self, group: str | None = None) -> None:
        with self._lock:
            groups = [group] if group else ["A", "B"]
            for g in groups:
                p = self._ports.pop(g, None)
                if p is not None:
                    p.close_port()
                self._port_names.pop(g, None)

    # ---------------------------------------------------------------- probe

    def probe_identity(self, timeout_s: float = 0.7) -> list[dict]:
        """Locate a sound module by sending a Universal Identity Request on
        every output port and listening on the matching input port.

        The SD-80 answers as a Roland device (manufacturer byte 41H). Useful
        when the module is reached through a generic MIDI interface (e.g. an
        audio interface's MIDI OUT) instead of its own USB ports.
        """
        if rtmidi is None:
            raise RuntimeError("python-rtmidi is not installed")
        request = [0xF0, 0x7E, 0x7F, 0x06, 0x01, 0xF7]
        out_names = self.list_ports()
        midi_in = rtmidi.MidiIn()
        in_names = list(midi_in.get_ports())
        del midi_in
        def norm(n: str) -> str:
            return re.sub(r"\d+\s*$", "", n.lower().replace("out", "in").strip())

        def find_in_port(out_name: str) -> str | None:
            if out_name in in_names:
                return out_name
            m = norm(out_name)
            for n in in_names:
                if norm(n) == m:
                    return n
            return None

        results: list[dict] = []
        for i, out_name in enumerate(out_names):
            in_name = find_in_port(out_name)
            if in_name is None:
                results.append({"out_index": i, "out_name": out_name,
                                "in_name": None, "answered": False, "replies": []})
                continue
            replies: list[list[int]] = []
            midi_out = rtmidi.MidiOut()
            midi_in = rtmidi.MidiIn()
            try:
                out_idx = out_names.index(out_name)
                in_idx = in_names.index(in_name)
                midi_out.open_port(out_idx)
                midi_in.open_port(in_idx)
                midi_in.set_callback(lambda msg, ts, _r=replies: _r.append(msg[0]))
                midi_in.ignore_types(False, False, False)
                midi_out.send_message(request)
                end = time.time() + timeout_s
                while time.time() < end:
                    time.sleep(0.02)
            except (rtmidi.RtMidiError, RuntimeError, ValueError):
                pass
            finally:
                try:
                    midi_in.close_port(); midi_out.close_port()
                except Exception:
                    pass
            parsed = []
            for r in replies:
                if len(r) > 8 and r[0] == 0xF0 and r[1] == 0x7E and r[3] == 0x06 and r[4] == 0x02:
                    parsed.append({
                        "hex": " ".join(f"{b:02X}" for b in r),
                        "manufacturer": f"{r[5]:02X}",
                        "family": " ".join(f"{b:02X}" for b in r[6:8]),
                        "model": " ".join(f"{b:02X}" for b in r[8:10]),
                        "version": ".".join(str(b) for b in r[10:14]),
                        "is_roland": r[5] == 0x41,
                    })
            results.append({
                "out_index": i, "out_name": out_name, "in_name": in_name,
                "answered": bool(parsed), "replies": parsed,
            })
        return results

    # ---------------------------------------------------------------- send

    @property
    def port_names(self) -> dict[str, str]:
        return dict(self._port_names)

    def connected(self) -> bool:
        return bool(self._ports)

    def send(self, message: list[int], group: str = "A") -> bool:
        """Send a raw MIDI byte list to a group's port. Returns True if sent."""
        if group not in ("A", "B"):
            raise ValueError("group must be 'A' or 'B'")
        with self._lock:   # one writer at a time: scheduler thread vs. request threads
            port = self._ports.get(group)
            if port is None:
                return False
            port.send_message([int(b) & 0xFF for b in message])
        return True
