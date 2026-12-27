"""What this app has to remember: where the chain sits, and the training app."""

import json
import logging
from pathlib import Path

from .gears import PhysicalGear

LOG = logging.getLogger(__name__)

PATH = Path.home() / ".virtual-gear-bridge.json"
DEFAULT_GEAR = PhysicalGear(39, 14)


def load_gear(path: Path = PATH) -> PhysicalGear:
    try:
        return PhysicalGear.parse(_load(path)["gear"])
    except KeyError:
        pass
    except (ValueError, AttributeError) as error:
        LOG.warning("Ignored the gear in %s: %r", path, error)
    return DEFAULT_GEAR


def save_gear(gear: PhysicalGear, path: Path = PATH) -> None:
    _save(path, gear=str(gear))


def load_app(path: Path = PATH) -> str | None:
    """The key of the training app that was last chosen."""
    return _load(path).get("app")


def save_app(key: str, path: Path = PATH) -> None:
    _save(path, app=key)


def _load(path: Path) -> dict:
    try:
        saved = json.loads(path.read_text("utf-8"))
        if not isinstance(saved, dict):
            raise ValueError("expected an object")
        return saved
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as error:
        LOG.warning("Ignored the settings in %s: %r", path, error)
    return {}


def _save(path: Path, **changes: str) -> None:
    path.write_text(json.dumps(_load(path) | changes), "utf-8")
