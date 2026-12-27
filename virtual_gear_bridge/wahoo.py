"""Wahoo's proprietary trainer commands, as bytes."""

import struct
from uuid import UUID

CONTROL = UUID("a026e005-0a7d-4ab3-97fa-f1500f9feb8b")

UNLOCK = bytes([0x20, 0xEE, 0xFC])
_ERG, _SIM, _GRADE, _WHEEL = 0x42, 0x43, 0x46, 0x48

_ROLLING_RESISTANCE = 0.004
_WIND_RESISTANCE = 0.4  # kg/m


def _uint16(value: float) -> int:
    return min(max(round(value), 0), 0xFFFF)


def erg(watts: int) -> bytes:
    return struct.pack("<BH", _ERG, _uint16(watts))


def simulation(weight_kg: float) -> bytes:
    return struct.pack(
        "<BHHH",
        _SIM,
        _uint16(weight_kg * 100),
        _uint16(_ROLLING_RESISTANCE * 1000),
        _uint16(_WIND_RESISTANCE * 1000),
    )


def grade(percent: float) -> bytes:
    """-100 % .. 100 % mapped onto the full 16-bit range."""
    return struct.pack("<BH", _GRADE, _uint16((percent / 100 + 1) * 65535 / 2))


def wheel_circumference(millimetres: float) -> bytes:
    return struct.pack("<BH", _WHEEL, _uint16(millimetres * 10))


def parse_response(response: bytes) -> tuple[int, bool] | None:
    """(opcode, accepted) for a command response, None for anything else."""
    if len(response) < 3 or response[0] != 0x01:
        return None
    return response[1], response[2] == 0x01
