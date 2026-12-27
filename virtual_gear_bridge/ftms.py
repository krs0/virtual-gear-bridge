"""Standard Bluetooth trainer formats: Fitness Machine and Cycling Power."""

import struct
import time
from collections.abc import Callable
from dataclasses import replace
from uuid import UUID

from .model import Command, SetGrade, Telemetry


def bluetooth_uuid(short: int) -> UUID:
    return UUID(f"0000{short:04x}-0000-1000-8000-00805f9b34fb")


FITNESS_MACHINE = bluetooth_uuid(0x1826)
FEATURE = bluetooth_uuid(0x2ACC)
INDOOR_BIKE_DATA = bluetooth_uuid(0x2AD2)
TRAINING_STATUS = bluetooth_uuid(0x2AD3)
RESISTANCE_RANGE = bluetooth_uuid(0x2AD6)
CONTROL_POINT = bluetooth_uuid(0x2AD9)

CYCLING_POWER = bluetooth_uuid(0x1818)
SENSOR_LOCATION = bluetooth_uuid(0x2A5D)
POWER_MEASUREMENT = bluetooth_uuid(0x2A63)
POWER_FEATURE = bluetooth_uuid(0x2A65)

REQUEST_CONTROL, RESET, _START, _STOP, _SIMULATION = 0x00, 0x01, 0x07, 0x08, 0x11
_SUCCESS, _NOT_SUPPORTED, _INVALID_PARAMETER = 0x01, 0x02, 0x03


def handle_control_point(data: bytes) -> tuple[Command | None, bytes]:
    """Decode a control point write into a command and the indication to answer with."""
    if not data:
        raise ValueError("empty control point write")
    opcode = data[0]
    command: Command | None = None
    result = _SUCCESS
    if opcode == _SIMULATION and len(data) >= 5:
        # wind speed, then grade in 0.01 %
        command = SetGrade(struct.unpack_from("<h", data, 3)[0] / 100)
    elif opcode == _SIMULATION:
        result = _INVALID_PARAMETER
    elif opcode not in (REQUEST_CONTROL, RESET, _START, _STOP):
        result = _NOT_SUPPORTED
    return command, bytes([0x80, opcode, result])


def parse_control_point_response(response: bytes) -> tuple[int, bool] | None:
    """(opcode, accepted) for a command response, None for anything else."""
    if len(response) < 3 or response[0] != 0x80:
        return None
    return response[1], response[2] == _SUCCESS


def encode_indoor_bike_data(telemetry: Telemetry) -> bytes:
    flags = 1 << 2 | 1 << 6  # cadence and power; speed is present when bit 0 is clear
    return struct.pack(
        "<HHHh",
        flags,
        round(telemetry.speed * 100),
        round(telemetry.cadence * 2),
        telemetry.power,
    )


# (flag bit, size) of the optional fields that precede instantaneous power.
_BIKE_FIELDS = ((1, 2), (2, 2), (3, 2), (4, 3), (5, 2), (6, 2))


def update_from_indoor_bike_data(telemetry: Telemetry, data: bytes) -> Telemetry:
    """Apply one notification. Trainers may split fields over several of them."""
    try:
        (flags,) = struct.unpack_from("<H", data)
        offset = 2
        if not flags & 1:
            telemetry = replace(telemetry, speed=struct.unpack_from("<H", data, offset)[0] / 100)
            offset += 2
        for bit, size in _BIKE_FIELDS:
            if not flags & 1 << bit:
                continue
            if bit == 2:
                telemetry = replace(
                    telemetry, cadence=struct.unpack_from("<H", data, offset)[0] / 2
                )
            elif bit == 6:
                telemetry = replace(
                    telemetry, power=max(0, struct.unpack_from("<h", data, offset)[0])
                )
            offset += size
    except struct.error as error:
        raise ValueError(f"truncated Indoor Bike Data: {data.hex(' ')}") from error
    return telemetry


class PowerMeasurementEncoder:
    """Cycling Power reports cadence as crank turns and when the last one finished."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._last_update = clock()
        self._turns = 0.0
        self._last_turn_at = 0.0

    def encode(self, telemetry: Telemetry) -> bytes:
        now = self._clock()
        turns_per_second = telemetry.cadence / 60
        before = int(self._turns)
        self._turns += turns_per_second * (now - self._last_update)
        self._last_update = now
        if int(self._turns) > before:
            self._last_turn_at = now - (self._turns % 1) / turns_per_second
        return struct.pack(
            "<HhHH",
            1 << 5,  # crank revolution data present
            telemetry.power,
            int(self._turns) & 0xFFFF,
            round(self._last_turn_at * 1024) & 0xFFFF,
        )
