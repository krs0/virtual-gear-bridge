import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from virtual_gear_bridge import ftms, kickr
from virtual_gear_bridge.model import Telemetry


class FakeClient:
    """Stands in for BleakClient and confirms every Wahoo command."""

    status = 0x01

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
        self.handlers[uuid](None, bytearray([0x01, data[0], self.status]))


async def find_device(*_, **__):
    return SimpleNamespace(name="KICKR 1234", address="AA:BB")


@patch.object(kickr, "BleakClient", FakeClient)
@patch.object(kickr.BleakScanner, "find_device_by_filter", find_device)
class KickrTests(unittest.IsolatedAsyncioTestCase):
    async def test_modes_and_restoring_the_trainer(self):
        async with asyncio.timeout(0.9):  # fails if confirmations are not recognised
            async with kickr.Kickr(lambda _: None, lambda: None) as trainer:
                await trainer.set_weight(83)
                await trainer.set_grade(100)
                await trainer.set_grade(-100)
                await trainer.set_power(250)
                await trainer.set_grade(100)
        sim = "436c2004009001"
        self.assertEqual(
            FakeClient.last.writes,
            ["20eefc", sim, "46ffff", "460000", "42fa00", sim, "46ffff"]
            + ["48dc50", "460080"],  # normal wheel, flat road
        )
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
