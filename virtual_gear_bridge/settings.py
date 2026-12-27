"""The one thing the app has to remember: where the chain sits."""

import json
import logging
from pathlib import Path

from .gears import PhysicalGear

LOG = logging.getLogger(__name__)

PATH = Path.home() / ".virtual-gear-bridge.json"
DEFAULT_GEAR = PhysicalGear(39, 14)


def load_gear(path: Path = PATH) -> PhysicalGear:
    try:
        return PhysicalGear.parse(json.loads(path.read_text("utf-8"))["gear"])
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        LOG.warning("Ignored the settings in %s: %r", path, error)
    return DEFAULT_GEAR


def save_gear(gear: PhysicalGear, path: Path = PATH) -> None:
    path.write_text(json.dumps({"gear": str(gear)}), "utf-8")
