"""What a training app needs from the bridge. Everything else is shared."""

from collections.abc import Callable
from dataclasses import dataclass

from ..dircon import Identity, Service


@dataclass(frozen=True)
class TrainingApp:
    key: str
    name: str  # as people know it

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
