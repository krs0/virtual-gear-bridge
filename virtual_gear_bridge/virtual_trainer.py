"""The trainer Rouvy sees: its identity, its services, and what it reports."""

import logging
from collections.abc import Callable
from ipaddress import IPv4Address
from uuid import UUID
from zlib import crc32

from . import ftms, zwift
from .dircon import Characteristic, DirconServer, Identity, Property, Replies, Service
from .model import Command, SetGrade, Telemetry

LOG = logging.getLogger(__name__)

DEFAULT_PORT = 36866
DEFAULT_NAME = "KICKR V5 Virtual"


def identity_for(address: str, name: str = DEFAULT_NAME) -> Identity:
    """The trainer's identity on the network, unique to this IPv4 address and name.

    Rouvy remembers a trainer's MAC together with its IP address. Once it fails to
    reach the saved address it ignores that MAC, so a new address needs a new MAC.
    It also keeps showing the name it saved for a MAC, so a new name needs one too.

    Rouvy may also judge a trainer by the MAC's prefix. This one, an Elite Avanti's,
    was accepted in testing; other prefixes are untested.
    """
    number = (int(IPv4Address(address)) ^ crc32(name.encode())) & 0xFFFF
    serial = f"{number:05}"
    return Identity(
        name=name,
        serial=serial,
        mac=f"24:DC:C3:E3:{number >> 8:02X}:{number & 0xFF:02X}",
        advertised_uuids=("0x1826", str(zwift.SERVICE).upper()),
    )


SERVICES = (
    Service(
        ftms.FITNESS_MACHINE,
        (
            Characteristic(ftms.FEATURE, Property.READ, bytes.fromhex("835400000ce00000")),
            Characteristic(ftms.RESISTANCE_RANGE, Property.READ, bytes.fromhex("0a0096000a00")),
            Characteristic(ftms.CONTROL_POINT, Property.WRITE | Property.INDICATE),
            Characteristic(ftms.INDOOR_BIKE_DATA, Property.NOTIFY),
            Characteristic(ftms.TRAINING_STATUS, Property.READ, b"\x00\x01"),
        ),
    ),
    Service(
        ftms.CYCLING_POWER,
        (
            Characteristic(ftms.POWER_FEATURE, Property.READ, bytes.fromhex("08000000")),
            Characteristic(ftms.SENSOR_LOCATION, Property.READ, b"\x0d"),
            Characteristic(ftms.POWER_MEASUREMENT, Property.NOTIFY),
        ),
    ),
    Service(
        zwift.SERVICE,
        (
            Characteristic(zwift.CONTROL, Property.WRITE),
            Characteristic(zwift.RIDING_DATA, Property.NOTIFY),
            Characteristic(zwift.RESPONSE, Property.INDICATE),
        ),
    ),
)


class VirtualTrainer:
    def __init__(
        self,
        on_command: Callable[[Command], None],
        *,
        address: str,
        port: int = DEFAULT_PORT,
        name: str = DEFAULT_NAME,
    ):
        self.identity = identity_for(address, name)
        self._on_command = on_command
        self._zwift = zwift.ZwiftSession(self.identity.serial)
        self._power = ftms.PowerMeasurementEncoder()
        self.server = DirconServer(
            SERVICES, self._handle_write, self._app_left, address=address, port=port
        )

    async def start(self, *, advertise: bool = True) -> None:
        await self.server.start()
        if advertise:
            await self.server.advertise(self.identity)

    async def close(self) -> None:
        await self.server.close()

    async def publish(self, telemetry: Telemetry) -> None:
        await self.server.notify(ftms.INDOOR_BIKE_DATA, ftms.encode_indoor_bike_data(telemetry))
        await self.server.notify(ftms.POWER_MEASUREMENT, self._power.encode(telemetry))
        await self.server.notify(zwift.RIDING_DATA, zwift.encode_riding_data(telemetry))

    def _handle_write(self, characteristic: UUID, data: bytes) -> Replies:
        if characteristic == ftms.CONTROL_POINT:
            command, indication = ftms.handle_control_point(data)
            if command:
                self._on_command(command)
            elif indication[2] != 1:
                LOG.warning("Unsupported FTMS command from the app: %s", data.hex(" "))
            return [(ftms.CONTROL_POINT, indication)]

        commands, replies = self._zwift.handle(data)
        if commands is None:
            LOG.warning("Unknown Zwift message from the app: %s", data.hex(" "))
        for command in commands or ():
            self._on_command(command)
        return replies

    def _app_left(self) -> None:
        self._on_command(SetGrade(0))  # never leave the rider on a climb
