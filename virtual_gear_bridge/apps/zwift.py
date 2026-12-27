"""Zwift: how it recognises a trainer, and what to choose in it.

Zwift connects and sends its gears, but this has not been ridden with yet.
"""

import uuid
from importlib import resources

from .. import ftms, services
from ..dircon import Identity
from ..zwift import RESPONSE, SERVICE, ZwiftSession
from .base import TrainingApp

_DEVICE_INFO_REQUEST = b"\x41\x08\x05"
_FIRST_RATIO = 24000  # gear 12 of 24, until Zwift sends its own


class Session(ZwiftSession):
    def __init__(self, serial: str):
        super().__init__(serial)
        self._ratio = _FIRST_RATIO

    def handle(self, data: bytes):
        if data == _DEVICE_INFO_REQUEST:
            return [], [(RESPONSE, self._device_info())]
        return super().handle(data)


def identity_for(address: str, name: str) -> Identity:
    offered = (ftms.FITNESS_MACHINE, ftms.CYCLING_POWER, SERVICE)
    return Identity(
        name=name,
        serial="0",
        mac=uuid.getnode().to_bytes(6, "big").hex(":").upper(),  # this computer's own
        advertised_uuids=tuple(str(service).upper() for service in offered),
    )


ZWIFT = TrainingApp(
    key="zwift",
    name="Zwift",
    color="#fc6719",
    trainer_name="Wahoo KICKR 0000",  # Zwift did not connect to "KICKR V5 Virtual"
    identity=identity_for,
    services=(services.FITNESS_MACHINE, services.CYCLING_POWER, services.ZWIFT),
    role="power and controllable",
    role_hint="power source, cadence and controllable trainer",
    setup_help=resources.files(__package__).joinpath("zwift.html").read_text("utf-8"),
    clicks_help="Pair them in Zwift, under Controls.",
    version_help="No minimum known for this app. Restart Zwift to get updates.",
    session=Session,
    publish_seconds=0.1,
)
