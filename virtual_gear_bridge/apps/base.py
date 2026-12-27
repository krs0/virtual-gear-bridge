"""What a training app needs from the bridge. Everything else is shared."""

from collections.abc import Callable
from dataclasses import dataclass

from ..dircon import Identity, Service
from ..zwift import ZwiftSession


@dataclass(frozen=True)
class TrainingApp:
    key: str  # for --for on the command line
    name: str  # as people know it
    color: str  # of its button; light enough for dark text

    # The trainer the app sees
    trainer_name: str
    identity: Callable[[str, str], Identity]  # (IPv4 address, trainer name)
    services: tuple[Service, ...]

    # What to choose the trainer as
    role: str  # short, for the steps
    role_hint: str  # in full

    # Parts of the window's help, as HTML
    setup_help: str  # what to choose in the app
    clicks_help: str  # how the app uses the Zwift Clicks
    version_help: str  # which version it needs

    # Override these for an app that talks differently
    session: Callable[[str], ZwiftSession] = ZwiftSession  # (serial number)
    publish_seconds: float = 0.25
