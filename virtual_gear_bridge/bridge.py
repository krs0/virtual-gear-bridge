"""Keeps the KICKR in the state the app asked for.

Commands only update the wanted state. One loop applies it, so bursts of shifts
collapse into the latest gear, writes never overlap, and a KICKR that drops out
gets the full state again when it returns.
"""

import asyncio
import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace
from typing import Protocol

from bleak.exc import BleakError

from .gears import PhysicalGear
from .model import (
    Command,
    Release,
    SetGearRatio,
    SetGrade,
    SetWeight,
    Telemetry,
    TrainerNotFound,
)

LOG = logging.getLogger(__name__)

RETRY_SECONDS = 2
CONNECT_PROBLEM = (  # what people see; the log has the details
    "Check that the KICKR isn't in use in another app, "
    "also on your phone."
)
DEFAULT_WEIGHT_KG = 83.0  # until the app sends its own


class Trainer(Protocol):
    @property
    def connected(self) -> bool: ...
    async def take_control(self) -> None: ...
    async def release(self) -> None: ...
    async def set_weight(self, kilograms: float) -> None: ...
    async def set_wheel(self, millimetres: float) -> None: ...
    async def set_grade(self, percent: float) -> None: ...


# (on_telemetry, on_disconnect) -> a trainer that is connected inside `async with`
Connect = Callable[
    [Callable[[Telemetry], None], Callable[[], None]], AbstractAsyncContextManager[Trainer]
]


@dataclass(frozen=True)
class Wanted:
    gear: PhysicalGear
    weight_kg: float
    grade: SetGrade = SetGrade(0)
    ratio: float | None = None
    released: bool = False  # no training app needs the trainer

    @property
    def wheel(self) -> float:
        """The circumference in mm that gives the wanted gear."""
        return self.gear.wheel_for(self.ratio)


class Bridge:
    def __init__(self, connect: Connect, gear: PhysicalGear, weight_kg: float | None = None):
        self.telemetry: Telemetry | None = None  # None until the KICKR reports
        self.wanted = Wanted(gear, weight_kg or DEFAULT_WEIGHT_KG)
        self.fixed_weight = weight_kg is not None  # then the app's weight is ignored
        self.app_weight: SetWeight | None = None  # None until the app sends it
        self.connected = False
        self.error: str | None = None  # why it is not connected, in plain words
        self._connect = connect
        self._wake = asyncio.Event()

    def handle(self, command: Command) -> None:
        if isinstance(command, Release):
            wanted = replace(self.wanted, grade=SetGrade(0), ratio=None, released=True)
        elif isinstance(command, SetGearRatio):
            wanted = replace(self.wanted, ratio=command.ratio, released=False)
        elif isinstance(command, SetWeight):
            self.app_weight = command
            if self.fixed_weight:
                return
            wanted = replace(self.wanted, weight_kg=command.total, released=False)
        else:
            wanted = replace(self.wanted, grade=command, released=False)
        if wanted != self.wanted:
            LOG.info("%s", command)
            self._want(wanted)

    def use_gear(self, gear: PhysicalGear) -> None:
        """The chain now sits on this chainring and cog."""
        self._want(replace(self.wanted, gear=gear))

    def _want(self, wanted: Wanted) -> None:
        self.wanted = wanted
        self._wake.set()

    async def run(self) -> None:
        while True:
            try:
                async with self._connect(self._set_telemetry, self._wake.set) as trainer:
                    self.connected, self.error = True, None
                    await self._drive(trainer)
            except (BleakError, OSError) as error:
                self.error = str(error) if isinstance(error, TrainerNotFound) else CONNECT_PROBLEM
                LOG.error("KICKR unavailable: %s", str(error) or type(error).__name__)
            self.connected = False
            self.telemetry = None  # do not keep reporting the last power
            await asyncio.sleep(RETRY_SECONDS)

    async def _drive(self, trainer: Trainer) -> None:
        applied: Wanted | None = None
        while trainer.connected:
            self._wake.clear()
            wanted = self.wanted
            if wanted.released:
                await trainer.release()
                applied = None  # it may have forgotten everything
            elif wanted != applied:
                if applied is None:
                    await trainer.take_control()
                if applied is None or wanted.weight_kg != applied.weight_kg:
                    await trainer.set_weight(wanted.weight_kg)
                if applied is None or wanted.wheel != applied.wheel:
                    await trainer.set_wheel(wanted.wheel)
                # Always repeat the grade: the KICKR recalculates it for the new wheel.
                await trainer.set_grade(wanted.grade.percent)
                applied = wanted
            await self._wake.wait()
        raise ConnectionError("Bluetooth connection lost")

    def _set_telemetry(self, telemetry: Telemetry) -> None:
        self.telemetry = telemetry
