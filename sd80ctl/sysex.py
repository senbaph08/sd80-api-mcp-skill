"""Roland MIDI System Exclusive message builders.

Mode-switch messages are the exact byte sequences printed in the SD-80
Owner's Manual "Controlling the SD-80 via MIDI" chapter:

    GM2 mode     GM2 System On  F0 7E 7F 09 03 F7
    Native mode  Native On      F0 41 10 00 48 12 00 00 00 00 00 00 F7
    GS mode      GS Reset       F0 41 10 42 12 40 00 7F 00 41 F7
    XGlite mode  XG System On   F0 43 10 4C 00 00 7E 00 F7

Roland DT1 (data set 12H) messages carry a checksum:
    F0 41 <device> <model...> 12 <address> <data> <checksum> F7
    checksum = (128 - (sum(address+data) & 0x7F)) & 0x7F
"""

from __future__ import annotations

F0 = 0xF0
F7 = 0xF7

ROLAND_ID = 0x41
CMD_DT1 = 0x12

MODEL_SD80 = (0x00, 0x48)  # SD-80 / SD-90 family (Native-mode parameter space)
MODEL_GS = (0x42,)         # GS format (SC-88 family)


def roland_checksum(address: list[int], data: list[int]) -> int:
    total = sum(address) + sum(data)
    return (128 - (total & 0x7F)) & 0x7F


def dt1(model: tuple[int, ...], address: list[int], data: list[int],
        device_id: int = 0x10) -> list[int]:
    """Build a Roland DT1 System Exclusive message (with checksum).

    device_id is the on-the-wire byte: 0x10..0x1F (the panel displays these
    as 17..32; factory setting 17 = 0x10).
    """
    if not 0x10 <= device_id <= 0x1F:
        raise ValueError("device_id must be 0x10..0x1F (panel display 17..32)")
    msg = [F0, ROLAND_ID, device_id, *model, CMD_DT1, *address, *data]
    msg.append(roland_checksum(address, data))
    msg.append(F7)
    return msg


# ---------------------------------------------------------------- mode switches

def gm1_system_on() -> list[int]:
    return [F0, 0x7E, 0x7F, 0x09, 0x01, F7]


def gm2_system_on() -> list[int]:
    return [F0, 0x7E, 0x7F, 0x09, 0x03, F7]


def native_on(device_id: int = 0x10) -> list[int]:
    """'Native On' — switch the SD-80 into Native mode (manual p.53).

    Printed as F0 41 10 00 48 12 00 00 00 00 00 00 F7 (no checksum byte).
    """
    return [F0, ROLAND_ID, device_id, *MODEL_SD80, CMD_DT1,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, F7]


def gs_reset(device_id: int = 0x10) -> list[int]:
    return [F0, ROLAND_ID, device_id, *MODEL_GS, CMD_DT1,
            0x40, 0x00, 0x7F, 0x00, 0x41, F7]


def xg_system_on() -> list[int]:
    return [F0, 0x43, 0x10, 0x4C, 0x00, 0x00, 0x7E, 0x00, F7]


MODE_SYSEX = {
    "gm1": gm1_system_on,
    "gm2": gm2_system_on,
    "native": native_on,
    "gs": gs_reset,
    "xg": xg_system_on,
}


def set_mode(mode: str, device_id: int = 0x10) -> list[int]:
    try:
        return MODE_SYSEX[mode]()
    except KeyError:
        raise ValueError(f"unknown mode {mode!r}: use one of {sorted(MODE_SYSEX)}") from None


# ---------------------------------------------------------------- part helpers

def gs_part_mode(part: int, mode: int, device_id: int = 0x10) -> list[int]:
    """Set a part to Normal(0)/Drum1(1)/Drum2(2) (manual p.56).

    Address 40 1p 15 with p = 0x10 + (part - 1); sent with the SD-80 model ID
    as in the manual's example (part 11 -> 40 1A 15, data 02, checksum 0F).
    In Native mode you normally do not need this: bank MSB 104-107 switches a
    part to a Drum part automatically.
    """
    if not 1 <= part <= 16:
        raise ValueError("part must be 1..16")
    if mode not in (0, 1, 2):
        raise ValueError("mode must be 0 (normal), 1 (drum1) or 2 (drum2)")
    p = 0x10 + part - 1
    return dt1(MODEL_SD80, [0x40, p, 0x15], [mode], device_id)


def hex_list(msg: list[int]) -> str:
    return " ".join(f"{b:02X}" for b in msg)


def parse_hex(text: str) -> list[int]:
    """Parse 'F0 41 10 ... F7' (or comma/colon separated) into a byte list."""
    cleaned = text.replace(",", " ").replace(":", " ").replace(";", " ")
    parts = [p for p in cleaned.split() if p]
    out = []
    for p in parts:
        v = int(p, 16) if all(c in "0123456789abcdefABCDEF" for c in p) else None
        if v is None or not 0 <= v <= 255:
            raise ValueError(f"invalid hex byte {p!r}")
        out.append(v)
    return out
