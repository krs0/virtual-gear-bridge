"""The physical KICKR, over Bluetooth LE."""

import asyncio
import logging
from collections.abc import Callable
from uuid import UUID

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from . import ftms, wahoo
from .gears import WHEEL_MM
from .model import Telemetry, TrainerNotFound

LOG = logging.getLogger(__name__)

SCAN_SECONDS = 15
ACK_SECONDS = 1


class Kickr:
    """Use as an async context manager. Releases the trainer at the end."""

    def __init__(
        self,
        on_telemetry: Callable[[Telemetry], None],
        on_disconnect: Callable[[], None],
        *,
        address: str | None = None,
    ):
        self._on_telemetry = on_telemetry
        self._on_disconnect = on_disconnect
        self._address = address
        self._weight_kg = 0.0  # the bridge sets it before the first grade
        self._telemetry = Telemetry()
        self._controlling = False
        self._simulating = False
        self._resettable = False  # listening to the answers of the FTMS control point
        self._pending: tuple[int, asyncio.Future] | None = None
        self._client: BleakClient | None = None

    @property
    def connected(self) -> bool:
        return self._client is not None and self._client.is_connected

    async def __aenter__(self) -> "Kickr":
        LOG.info("Looking for the KICKR...")
        device = await BleakScanner.find_device_by_filter(self._matches, timeout=SCAN_SECONDS)
        if device is None:
            raise TrainerNotFound(
                "Check that it is plugged in, and close other apps that use it."
            )
        self._client = BleakClient(device, disconnected_callback=lambda _: self._on_disconnect())
        await self._client.connect()
        try:
            await self._client.start_notify(wahoo.CONTROL, self._handle_response)
            await self._client.start_notify(ftms.INDOOR_BIKE_DATA, self._handle_bike_data)
        except BaseException:
            await self._client.disconnect()
            raise
        LOG.info("Connected to %s (%s)", device.name, device.address)
        return self

    async def __aexit__(self, *_) -> None:
        try:
            if self.connected:
                await self.release()
        finally:
            await self._client.disconnect()

    async def take_control(self) -> None:
        """Needed before anything else is set, and again after a release."""
        self._controlling = True
        await self._send(wahoo.UNLOCK)

    async def release(self) -> None:
        """Leave the trainer flat with its normal wheel, and give up control."""
        if not self._controlling:
            return
        await self.set_wheel(WHEEL_MM)
        await self.set_grade(0)
        self._controlling = self._simulating = False
        try:
            if not self._resettable:
                await self._client.start_notify(ftms.CONTROL_POINT, self._handle_ftms_response)
                self._resettable = True
            for opcode in (ftms.REQUEST_CONTROL, ftms.RESET):  # a reset needs control first
                await self._send(bytes([opcode]), ftms.CONTROL_POINT)
        except BleakError as error:  # flat is good enough, and the connection still works
            LOG.warning("Could not reset the KICKR: %s", error)

    async def set_wheel(self, millimetres: float) -> None:
        await self._send(wahoo.wheel_circumference(millimetres))

    async def set_weight(self, kilograms: float) -> None:
        """Takes effect with the next grade."""
        self._weight_kg = kilograms
        self._simulating = False

    async def set_grade(self, percent: float) -> None:
        if not self._simulating:  # needed once, and again after a new weight
            await self._send(wahoo.simulation(self._weight_kg))
            self._simulating = True
        await self._send(wahoo.grade(percent))

    async def _send(self, command: bytes, characteristic: UUID = wahoo.CONTROL) -> None:
        acknowledged = asyncio.get_running_loop().create_future()
        self._pending = command[0], acknowledged
        LOG.debug("KICKR <- %s", command.hex(" "))
        await self._client.write_gatt_char(characteristic, command, response=True)
        try:
            accepted = await asyncio.wait_for(acknowledged, ACK_SECONDS)
            # The KICKR V5 answers UNLOCK with status 2, yet obeys what follows.
            if not accepted and command != wahoo.UNLOCK:
                LOG.warning("KICKR refused command %s", command.hex(" "))
        except TimeoutError:
            LOG.warning("KICKR did not confirm command %s", command.hex(" "))
        finally:
            self._pending = None

    def _handle_response(self, _, data: bytearray) -> None:
        LOG.debug("KICKR -> %s", data.hex(" "))
        self._confirm(wahoo.parse_response(data))

    def _handle_ftms_response(self, _, data: bytearray) -> None:
        LOG.debug("KICKR -> FTMS %s", data.hex(" "))
        self._confirm(ftms.parse_control_point_response(data))

    def _confirm(self, response: tuple[int, bool] | None) -> None:
        if self._pending is None:
            return
        opcode, acknowledged = self._pending
        if response and response[0] == opcode and not acknowledged.done():
            acknowledged.set_result(response[1])

    def _handle_bike_data(self, _, data: bytearray) -> None:
        try:
            self._telemetry = ftms.update_from_indoor_bike_data(self._telemetry, bytes(data))
        except ValueError as error:
            LOG.warning("Ignored KICKR data: %s", error)
            return
        LOG.debug("KICKR -> %s", self._telemetry)
        self._on_telemetry(self._telemetry)

    def _matches(self, device, advertisement) -> bool:
        if self._address:
            return device.address.lower() == self._address.lower()
        name = advertisement.local_name or device.name or ""
        return name.upper().startswith(("KICKR", "WAHOO KICKR"))
