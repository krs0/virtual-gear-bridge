"""Zwift's trainer protocol: the channel that carries virtual gears.

Standard FTMS has no notion of a gear, so apps use this service instead. A
message is one type byte followed by a protobuf. The app writes gear ratio
and grade; the trainer reports riding data and confirms gears.
"""

from collections.abc import Iterator
from uuid import UUID

from .model import Command, SetGearRatio, SetGrade, SetWeight, Telemetry


def _zwift_uuid(number: int) -> UUID:
    return UUID(f"{number:08x}-19ca-4651-86e5-fa29dcdd09d1")


SERVICE = _zwift_uuid(1)
RIDING_DATA = _zwift_uuid(2)  # notify
CONTROL = _zwift_uuid(3)  # write
RESPONSE = _zwift_uuid(4)  # indicate

_HANDSHAKE = b"RideOn"
_GET_INFO, _RIDING_DATA, _TRAINER_COMMAND, _INFO, _SET_LOG_LEVEL = 0x00, 0x03, 0x04, 0x3C, 0x41
_INFO_DEVICE, _INFO_GEAR = 0, 520

Fields = dict[int, int | bytes]


def _varint(value: int) -> bytes:
    encoded = bytearray()
    while value > 0x7F:
        encoded.append(value & 0x7F | 0x80)
        value >>= 7
    encoded.append(value)
    return bytes(encoded)


def encode_fields(*fields: tuple[int, int | bytes]) -> bytes:
    encoded = b""
    for number, value in fields:
        if isinstance(value, int):
            encoded += _varint(number << 3) + _varint(value)
        else:
            encoded += _varint(number << 3 | 2) + _varint(len(value)) + value
    return encoded


def decode_fields(data: bytes) -> Fields:
    return dict(_iter_fields(data))


def _iter_fields(data: bytes) -> Iterator[tuple[int, int | bytes]]:
    position = 0

    def take(count: int) -> bytes:
        nonlocal position
        if position + count > len(data):
            raise ValueError(f"truncated protobuf: {data.hex(' ')}")
        position += count
        return data[position - count : position]

    def varint() -> int:
        value = 0
        for shift in range(0, 70, 7):
            byte = take(1)[0]
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                return value
        raise ValueError(f"oversized varint: {data.hex(' ')}")

    while position < len(data):
        tag = varint()
        number, wire_type = tag >> 3, tag & 7
        if wire_type == 0:
            yield number, varint()
        elif wire_type == 1:
            yield number, take(8)
        elif wire_type == 2:
            yield number, take(varint())
        elif wire_type == 5:
            yield number, take(4)
        else:
            raise ValueError(f"unknown protobuf wire type {wire_type}: {data.hex(' ')}")


def _message(fields: Fields, number: int) -> Fields:
    value = fields.get(number, b"")
    if not isinstance(value, bytes):
        raise ValueError(f"field {number} should be a message")
    return decode_fields(value)


def _integer(fields: Fields, number: int) -> int | None:
    value = fields.get(number)
    if isinstance(value, bytes):
        raise ValueError(f"field {number} should be a number")
    return value


def decode_command(body: bytes) -> list[Command]:
    fields = decode_fields(body)
    commands: list[Command] = []
    # Field 3 is a target power, for ERG. This app is for gears, so it is left out: Rouvy
    # sends 100 W when a ride ends, and the KICKR would brake with nobody pedalling.
    zigzag = _integer(_message(fields, 4), 2)  # grade in 0.01 %
    if zigzag is not None:
        commands.append(SetGrade(((zigzag >> 1) ^ -(zigzag & 1)) / 100))
    physical = _message(fields, 5)
    ratio = _integer(physical, 2)  # ratio * 10000, zero when shifting is off
    if ratio is not None:
        commands.append(SetGearRatio(ratio / 10000 or None))
    rider = _integer(physical, 5)  # weights in 0.01 kg
    if rider:
        commands.append(SetWeight(rider / 100, (_integer(physical, 4) or 0) / 100))
    return commands


def encode_riding_data(telemetry: Telemetry) -> bytes:
    return bytes([_RIDING_DATA]) + encode_fields(
        (1, telemetry.power),
        (2, round(telemetry.cadence)),
        (3, round(telemetry.speed * 100)),
        (4, 0),  # heart rate
        (5, 0),
        (6, 0),
    )


class ZwiftSession:
    """Answers writes to CONTROL and extracts the commands in them."""

    def __init__(self, serial: str):
        self._serial = serial
        self._ratio = 0  # as last sent by the app, * 10000

    def handle(self, data: bytes) -> tuple[list[Command] | None, list[tuple[UUID, bytes]]]:
        """Return (commands, replies). Commands is None for a message we do not know."""
        if data.startswith(_HANDSHAKE):
            return [], [(RESPONSE, _HANDSHAKE + b"\x02\x00")]
        if not data:
            raise ValueError("empty write")
        kind, body = data[0], data[1:]
        if kind == _SET_LOG_LEVEL:
            return [], []
        if kind == _GET_INFO:
            requested = _integer(decode_fields(body), 1)
            if requested == _INFO_DEVICE:
                return [], [(RESPONSE, self._device_info())]
            if requested == _INFO_GEAR:
                return [], [(RESPONSE, self._gear_info())]
            if requested is not None:
                # "Nothing there", as a Zwift Click says. Rouvy waits 3 s for an answer.
                return [], [(RESPONSE, self._info(requested, b""))]
        if kind == _TRAINER_COMMAND:
            commands = decode_command(body)
            replies = []
            for command in commands:
                if isinstance(command, SetGearRatio):
                    self._ratio = round((command.ratio or 0) * 10000)
                    replies.append((RESPONSE, self._gear_info()))
            return commands, replies
        return None, []

    def _gear_info(self) -> bytes:
        return self._info(_INFO_GEAR, encode_fields((1, encode_fields((8, self._ratio)))))

    def _device_info(self) -> bytes:
        device = encode_fields(
            (1, 512),
            (2, bytes([5, 0, 5, 1])),  # firmware version
            (3, b"KICKR CORE\0"),
            (6, self._serial.encode().ljust(15, b"\0")),
            (7, b"1"),  # hardware revision
            (8, encode_fields((1, 1), (2, 20))),
        )
        # Rouvy reads nothing from the device when this outer field is missing.
        return self._info(_INFO_DEVICE, encode_fields((1, device)))

    @staticmethod
    def _info(number: int, content: bytes) -> bytes:
        return bytes([_INFO]) + encode_fields((1, number), (2, content))
