"""What the window shows, and what the user can change in it.

Between the window and the rest of the app. Knows nothing about pages, sockets or Bluetooth.
"""

from . import settings
from .apps import APPS, TrainingApp
from .bridge import Bridge
from .gears import PhysicalGear
from .virtual_trainer import TrainerHost


class Controller:
    def __init__(self, bridge: Bridge, host: TrainerHost):
        self._bridge = bridge
        self._host = host
        self._hidden = settings.load_hidden_apps()

    @property
    def app(self) -> TrainingApp:
        return self._host.trainer.app

    def shown(self) -> list[str]:
        """The keys of the training apps to show. The one in use always is."""
        return [key for key in APPS if key not in self._hidden or key == self.app.key]

    def state(self) -> dict:
        trainer, bridge = self._host.trainer, self._bridge
        wanted, telemetry = bridge.wanted, bridge.telemetry
        return {
            "name": trainer.identity.name,
            "app": trainer.app.key,
            "app_connected": trainer.server.has_clients,
            "kickr": bridge.connected,
            "error": bridge.error,
            "power": telemetry and telemetry.power,
            "cadence": telemetry and round(telemetry.cadence),
            "ratio": wanted.ratio,
            "grade": wanted.grade.percent,
            "chainring": wanted.gear.chainring,
            "cog": wanted.gear.cog,
            "shown": self.shown(),
        }

    async def change(self, values: dict) -> None:
        """Raises ValueError for a value it does not accept."""
        if "shown" in values:
            await self._show(values["shown"])
        if "app" in values:
            app = APPS.get(str(values["app"]))
            if app is None:
                raise ValueError("unknown training app")
            await self._use(app)
        if "gear" in values:
            gear = PhysicalGear.parse(str(values["gear"]))
            self._bridge.use_gear(gear)
            settings.save_gear(gear)

    async def _show(self, keys: list[str]) -> None:
        if not isinstance(keys, list) or not any(key in keys for key in APPS):
            raise ValueError("at least one training app has to stay on")
        if self.app.key not in keys:
            await self._use(next(app for key, app in APPS.items() if key in keys))
        self._hidden = [key for key in APPS if key not in keys]
        settings.save_hidden_apps(self._hidden)

    async def _use(self, app: TrainingApp) -> None:
        if app is not self.app:
            await self._host.use(app)
            settings.save_app(app.key)
