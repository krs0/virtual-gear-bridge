"""The trainer the training app sees, and what it reports."""

import logging
from collections.abc import Callable
from uuid import UUID

from . import ftms, zwift
from .apps import TrainingApp
from .dircon import DirconServer, Replies
from .model import Command, SetGrade, Telemetry

LOG = logging.getLogger(__name__)

DEFAULT_PORT = 36866


class VirtualTrainer:
    def __init__(
        self,
        app: TrainingApp,
        on_command: Callable[[Command], None],
        *,
        address: str,
        port: int = DEFAULT_PORT,
        name: str | None = None,
    ):
        self.app = app
        self.identity = app.identity(address, name or app.trainer_name)
        self._on_command = on_command
        self._zwift = zwift.ZwiftSession(self.identity.serial)
        self._power = ftms.PowerMeasurementEncoder()
        self.server = DirconServer(
            app.services, self._handle_write, self._app_left, address=address, port=port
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
