import asyncio
import unittest
from unittest.mock import patch

from bleak.exc import BleakError

from virtual_gear_bridge import bridge as bridge_module
from virtual_gear_bridge.bridge import Bridge
from virtual_gear_bridge.gears import PhysicalGear
from virtual_gear_bridge.model import Release, SetGearRatio, SetGrade, SetWeight, Telemetry


class FakeTrainer:
    def __init__(self, on_telemetry, on_disconnect):
        self.on_telemetry, self.on_disconnect = on_telemetry, on_disconnect
        self.connected = False
        self.calls = []

    async def __aenter__(self):
        self.connected = True
        return self

    async def __aexit__(self, *_):
        self.connected = False

    def drop(self):
        self.connected = False
        self.on_disconnect()

    async def take_control(self):
        self.calls.append("take control")

    async def release(self):
        self.calls.append("release")

    async def set_weight(self, kilograms):
        self.calls.append(("weight", kilograms))

    async def set_wheel(self, millimetres):
        self.calls.append(("wheel", round(millimetres)))

    async def set_grade(self, percent):
        self.calls.append(("grade", percent))


START = ["take control", ("weight", 83), ("wheel", 2070), ("grade", 0)]


async def settle():
    await asyncio.sleep(0.02)


@patch.object(bridge_module, "RETRY_SECONDS", 0)
class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.trainers = []

        def connect(*callbacks):
            self.trainers.append(FakeTrainer(*callbacks))
            return self.trainers[-1]

        self.bridge = Bridge(connect, PhysicalGear(42, 14))
        self.task = asyncio.create_task(self.bridge.run())
        await settle()
        self.trainer = self.trainers[0]

    async def asyncTearDown(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)

    async def test_starts_neutral(self):
        self.assertEqual(self.trainer.calls, START)

    async def test_weight_from_the_app_replaces_the_default(self):
        self.trainer.calls.clear()
        self.bridge.handle(SetWeight(rider=79, bike=8))
        await settle()
        self.assertEqual(self.trainer.calls, [("weight", 87), ("grade", 0)])

    def test_a_given_weight_wins_over_the_app(self):
        bridge = Bridge(None, PhysicalGear(42, 14), 87)
        bridge.handle(SetWeight(rider=74, bike=7.5))
        self.assertEqual(bridge.wanted.weight_kg, 87)

    async def test_moving_the_chain_keeps_the_virtual_gear(self):
        self.bridge.handle(SetGearRatio(1.5))
        await settle()
        self.trainer.calls.clear()
        self.bridge.use_gear(PhysicalGear(28, 14))
        await settle()
        self.assertEqual(self.trainer.calls, [("wheel", 1552), ("grade", 0)])

    async def test_shifting_changes_the_wheel_and_keeps_the_grade(self):
        self.bridge.handle(SetGrade(6))
        await settle()
        self.trainer.calls.clear()
        self.bridge.handle(SetGearRatio(1.5))
        await settle()
        self.assertEqual(self.trainer.calls, [("wheel", 1035), ("grade", 6)])

    async def test_a_burst_of_shifts_applies_only_the_last(self):
        self.trainer.calls.clear()
        for ratio in (3.0, 2.5, 2.0, 1.5):
            self.bridge.handle(SetGearRatio(ratio))
        await settle()
        self.assertEqual(self.trainer.calls, [("wheel", 1035), ("grade", 0)])

    async def test_repeated_commands_are_not_resent(self):
        self.bridge.handle(SetGrade(3))
        await settle()
        self.trainer.calls.clear()
        self.bridge.handle(SetGrade(3))
        await settle()
        self.assertEqual(self.trainer.calls, [])

    async def test_reconnect_restores_state_and_clears_stale_power(self):
        self.bridge.handle(SetGrade(4))
        self.bridge.handle(SetGearRatio(1.5))
        self.trainer.on_telemetry(Telemetry(power=300))
        self.assertEqual(self.bridge.telemetry.power, 300)
        with self.assertLogs(bridge_module.LOG, "ERROR"):
            self.trainer.drop()
            await settle()
        self.assertIsNone(self.bridge.telemetry)
        self.assertEqual(
            self.trainers[1].calls,
            ["take control", ("weight", 83), ("wheel", 1035), ("grade", 4)],
        )

    async def test_lets_go_when_the_app_leaves_and_starts_afresh_for_the_next(self):
        self.bridge.handle(SetGrade(6))
        self.bridge.handle(SetGearRatio(1.5))
        await settle()
        self.trainer.calls.clear()
        self.bridge.handle(Release())
        await settle()
        self.assertEqual(self.trainer.calls, ["release"])
        self.trainer.calls.clear()
        self.bridge.handle(SetGrade(2))
        await settle()
        self.assertEqual(self.trainer.calls, START[:-1] + [("grade", 2)])

    async def test_technical_errors_stay_in_the_log(self):
        def fail(*_):
            raise BleakError("Characteristic a026e005 was not found!")

        bridge = Bridge(fail, PhysicalGear(42, 14))
        with self.assertLogs(bridge_module.LOG, "ERROR") as log:
            running = asyncio.create_task(bridge.run())
            await settle()
            running.cancel()
        self.assertIn("a026e005", log.output[0])
        self.assertEqual(bridge.error, bridge_module.CONNECT_PROBLEM)
