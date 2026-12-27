import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from bleak.exc import BleakError

from virtual_gear_bridge import ftms, kickr
from virtual_gear_bridge.model import Telemetry


class FakeClient:
    """Stands in for BleakClient and confirms every Wahoo command."""

    status = 0x01
    no_reset = False

    def __init__(self, _device, disconnected_callback):
        self.is_connected = False
        self.writes = []
        self.handlers = {}
        FakeClient.last = self

    async def connect(self):
        self.is_connected = True

    async def disconnect(self):
        self.is_connected = False

    async def start_notify(self, uuid, handler):
        self.handlers[uuid] = handler

    async def write_gatt_char(self, uuid, data, response):
        self.writes.append(data.hex())
        if uuid == ftms.CONTROL_POINT and self.no_reset:
            raise BleakError("not permitted")
        kind = 0x80 if uuid == ftms.CONTROL_POINT else 0x01
        self.handlers[uuid](None, bytearray([kind, data[0], self.status]))


async def find_device(*_, **__):
    return SimpleNamespace(name="KICKR 1234", address="AA:BB")


@patch.object(kickr, "BleakClient", FakeClient)
@patch.object(kickr.BleakScanner, "find_device_by_filter", find_device)
class KickrTests(unittest.IsolatedAsyncioTestCase):
    async def test_grades_and_restoring_the_trainer(self):
        async with asyncio.timeout(0.9):  # fails if confirmations are not recognised
            async with kickr.Kickr(lambda _: None, lambda: None) as trainer:
                await trainer.take_control()
                await trainer.set_weight(83)
                await trainer.set_grade(100)
                await trainer.set_grade(-100)
        sim = "436c2004009001"
        self.assertEqual(
            FakeClient.last.writes,
            ["20eefc", sim, "46ffff", "460000"]
            + ["48dc50", "460080", "00", "01"],  # normal wheel, flat road, reset
        )
        self.assertFalse(FakeClient.last.is_connected)

    async def test_releases_once_and_can_take_control_again(self):
        async with kickr.Kickr(lambda _: None, lambda: None) as trainer:
            await trainer.release()  # nothing to let go of yet
            self.assertEqual(FakeClient.last.writes, [])
            await trainer.take_control()
            await trainer.release()
            FakeClient.last.writes.clear()
            await trainer.release()
            self.assertEqual(FakeClient.last.writes, [])
            await trainer.take_control()
            await trainer.set_weight(83)
            await trainer.set_grade(0)
            self.assertEqual(FakeClient.last.writes, ["20eefc", "436c2004009001", "460080"])

    async def test_a_kickr_that_cannot_reset_is_still_left_flat(self):
        with self.assertLogs(kickr.LOG, "WARNING") as logs:
            async with kickr.Kickr(lambda _: None, lambda: None) as trainer:
                FakeClient.last.no_reset = True
                await trainer.take_control()
        self.assertIn("Could not reset", logs.output[0])
        self.assertEqual(FakeClient.last.writes[-2:], ["460080", "00"])
        self.assertFalse(FakeClient.last.is_connected)

    async def test_refused_commands_are_reported(self):
        async with kickr.Kickr(lambda _: None, lambda: None) as trainer:
            FakeClient.last.status = 0x02
            with self.assertLogs(kickr.LOG, "WARNING") as logs:
                await trainer.set_wheel(1000)
        self.assertIn("refused", logs.output[0])

    async def test_telemetry(self):
        seen = []
        telemetry = Telemetry(power=200, cadence=90, speed=30)
        async with kickr.Kickr(seen.append, lambda: None):
            notify = FakeClient.last.handlers[ftms.INDOOR_BIKE_DATA]
            notify(None, bytearray(ftms.encode_indoor_bike_data(telemetry)))
            with self.assertLogs(kickr.LOG, "WARNING"):
                notify(None, bytearray(b"\x44"))
        self.assertEqual(seen, [telemetry])
