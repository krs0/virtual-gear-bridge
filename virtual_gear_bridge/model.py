"""The vocabulary shared by the virtual trainer, the bridge and the KICKR."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Telemetry:
    power: int = 0  # W
    cadence: float = 0.0  # rpm
    speed: float = 0.0  # km/h


@dataclass(frozen=True)
class SetGrade:
    """Simulate a road gradient."""

    percent: float


@dataclass(frozen=True)
class SetPower:
    """Hold a target power (ERG)."""

    watts: int


@dataclass(frozen=True)
class SetGearRatio:
    """Select a virtual gear. None means virtual shifting is off."""

    ratio: float | None


@dataclass(frozen=True)
class SetWeight:
    """What the rider and the bike weigh, in kg."""

    rider: float
    bike: float

    @property
    def total(self) -> float:
        return self.rider + self.bike


Command = SetGrade | SetPower | SetGearRatio | SetWeight


class TrainerNotFound(ConnectionError):
    """Its text is shown to people as it is."""
