"""The training apps this bridge can work with, one module each.

To add one, write a module with a `TrainingApp` in it and list it here.
"""

from .base import TrainingApp
from .rouvy import ROUVY
from .zwift import ZWIFT

DEFAULT_APP = ROUVY
APPS = {app.key: app for app in (ROUVY, ZWIFT)}

__all__ = ["APPS", "DEFAULT_APP", "TrainingApp"]
