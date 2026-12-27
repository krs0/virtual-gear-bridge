import unittest
from types import SimpleNamespace
from unittest.mock import patch

from virtual_gear_bridge import settings
from virtual_gear_bridge.apps import APPS
from virtual_gear_bridge.bridge import Bridge
from virtual_gear_bridge.controller import Controller
from virtual_gear_bridge.gears import PhysicalGear
from virtual_gear_bridge.model import SetGearRatio, SetGrade, Telemetry


class FakeHost:
    fails = False

    def __init__(self):
        self._show(APPS["rouvy"])

    def _show(self, app):
        self.trainer = SimpleNamespace(
            app=app,
            identity=SimpleNamespace(name=app.trainer_name),
            server=SimpleNamespace(has_clients=False),
        )

    async def use(self, app):
        if self.fails:
            raise OSError("no")
        self._show(app)


class ControllerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.saved = {}
        self.enterContext(patch.object(settings, "_load", lambda _: dict(self.saved)))
        self.enterContext(
            patch.object(settings, "_save", lambda _, **changes: self.saved.update(changes))
        )
        self.host = FakeHost()
        self.bridge = Bridge(None, PhysicalGear(39, 14))
        self.controller = Controller(self.bridge, self.host)

    def test_state_before_anything_is_connected(self):
        self.assertEqual(
            self.controller.state(),
            {
                "name": "KICKR V5 Virtual", "app": "rouvy", "app_connected": False,
                "kickr": False, "error": None, "power": None, "cadence": None, "ratio": None,
                "grade": 0, "chainring": 39, "cog": 14, "shown": ["rouvy", "zwift"],
            },
        )

    def test_state_during_a_ride(self):
        self.bridge.handle(SetGrade(3.5))
        self.bridge.handle(SetGearRatio(2.04))
        self.bridge.telemetry = Telemetry(power=0, cadence=89.6)
        state = self.controller.state()
        self.assertEqual((state["ratio"], state["grade"]), (2.04, 3.5))
        self.assertEqual((state["power"], state["cadence"]), (0, 90))  # 0 W is a reading too

    async def test_turning_off_the_app_in_use_switches_to_the_other(self):
        await self.controller.change({"shown": ["zwift"]})
        state = self.controller.state()
        self.assertEqual((state["app"], state["shown"]), ("zwift", ["zwift"]))
        self.assertEqual(self.saved, {"app": "zwift", "hidden_apps": ["rouvy"]})
        await self.controller.change({"shown": ["rouvy", "zwift"]})
        state = self.controller.state()
        self.assertEqual((state["app"], state["shown"]), ("zwift", ["rouvy", "zwift"]))

    async def test_an_app_that_is_off_but_in_use_is_shown(self):
        self.saved["hidden_apps"] = ["rouvy"]  # and started with --for rouvy
        self.assertEqual(Controller(self.bridge, self.host).shown(), ["rouvy", "zwift"])

    async def test_refuses_nonsense_and_changes_nothing(self):
        for bad in (
            {"shown": []}, {"shown": ["other"]}, {"shown": "rouvy"}, {"shown": None},
            {"app": "other"}, {"app": None}, {"gear": "0x14"}, {"gear": None},
        ):
            with self.subTest(bad), self.assertRaises(ValueError):
                await self.controller.change(bad)
        self.assertEqual(self.saved, {})
        self.assertEqual(self.controller.state()["app"], "rouvy")

    async def test_a_failed_switch_is_not_remembered(self):
        self.host.fails = True
        for change in ({"app": "zwift"}, {"shown": ["zwift"]}):
            with self.assertRaises(OSError):
                await self.controller.change(change)
        self.assertEqual(self.saved, {})
