"""Virtual gears.

A gear decides how far the bike rolls per pedal turn. The chain never moves, so
we get the same effect by telling the trainer its wheel is larger or smaller.
The trainer then works out the right load for the grade by itself, and neither
the grade nor the reported power has to be altered.
"""

from dataclasses import dataclass

WHEEL_MM = 2070.0  # 700c road wheel, the KICKR's own default
_MIN_WHEEL_MM, _MAX_WHEEL_MM = 300.0, 6500.0  # upper bound: Wahoo's field ends at 6553.5


@dataclass(frozen=True)
class PhysicalGear:
    """The chainring and cog the chain really sits on."""

    chainring: int
    cog: int

    @classmethod
    def parse(cls, text: str) -> "PhysicalGear":
        chainring, cog = (int(part) for part in text.lower().split("x"))
        if chainring <= 0 or cog <= 0:
            raise ValueError("teeth must be positive")
        return cls(chainring, cog)

    def __str__(self) -> str:
        return f"{self.chainring}x{self.cog}"

    @property
    def ratio(self) -> float:
        return self.chainring / self.cog

    def wheel_for(self, virtual_ratio: float | None) -> float:
        """Wheel circumference in mm that makes this gear feel like virtual_ratio."""
        if virtual_ratio is None:
            return WHEEL_MM
        wheel = WHEEL_MM * virtual_ratio / self.ratio
        return min(max(wheel, _MIN_WHEEL_MM), _MAX_WHEEL_MM)
