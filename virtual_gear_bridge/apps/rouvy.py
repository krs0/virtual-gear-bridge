"""Rouvy: how it recognises a trainer, and what to choose in it."""

from importlib import resources
from ipaddress import IPv4Address
from zlib import crc32

from .. import services, zwift
from ..dircon import Identity
from .base import TrainingApp


def identity_for(address: str, name: str) -> Identity:
    """The trainer's identity on the network, unique to this IPv4 address and name.

    Rouvy remembers a trainer's MAC together with its IP address. Once it fails to
    reach the saved address it ignores that MAC, so a new address needs a new MAC.
    It also keeps showing the name it saved for a MAC, so a new name needs one too.

    Rouvy may also judge a trainer by the MAC's prefix. This one, an Elite Avanti's,
    was accepted in testing; other prefixes are untested.
    """
    number = (int(IPv4Address(address)) ^ crc32(name.encode())) & 0xFFFF
    return Identity(
        name=name,
        serial=f"{number:05}",
        mac=f"24:DC:C3:E3:{number >> 8:02X}:{number & 0xFF:02X}",
        advertised_uuids=("0x1826", str(zwift.SERVICE).upper()),
    )


ROUVY = TrainingApp(
    key="rouvy",
    name="Rouvy",
    color="#d05cf5",
    trainer_name="KICKR V5 Virtual",
    identity=identity_for,
    services=(services.FITNESS_MACHINE, services.CYCLING_POWER, services.ZWIFT),
    role="smart trainer",
    role_hint="smart trainer, and for power unless you have your own meter",
    setup_help=resources.files(__package__).joinpath("rouvy.html").read_text("utf-8"),
    clicks_help=(
        "To see or change what the other buttons do, open the remote controller menu "
        "at the top of Rouvy's device screen."
    ),
    version_help="<b>4.3.5 or newer</b>, tested with 4.8.6. Restart Rouvy to get updates.",
)
