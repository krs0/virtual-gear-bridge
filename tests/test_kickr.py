import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from virtual_gear_bridge import ftms, kickr
from virtual_gear_bridge.model import Telemetry, TrainerNotFound

from .pretend import PretendKickr


class KickrTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.kickr = PretendKickr()
        self.enterContext(self.kickr.plugged_in())

    async def test_grades_and_restoring_the_trainer(self):
        async with asyncio.timeout(0.9):  # fails if confirmations are not recognised
            async with kickr.Kickr(lambda _: None, lambda: None) as trainer:
                await trainer.take_control()
                await trainer.set_weight(83)
                await trainer.set_grade(100)
                await trainer.set_grade(-100)
        sim = "43 6c 20 04 00 90 01"
        self.assertEqual(
            self.kickr.written,
            ["20 ee fc", sim, "46 ff ff", "46 00 00"]
            + ["48 dc 50", "46 00 80", "00", "01"],  # normal wheel, flat road, reset
        )
        self.assertFalse(self.kickr.is_connected)

    async def test_releases_once_and_can_take_control_again(self):
        async with kickr.Kickr(lambda _: None, lambda: None) as trainer:
            await trainer.release()  # nothing to let go of yet
            self.assertEqual(self.kickr.written, [])
            await trainer.take_control()
            await trainer.release()
            self.kickr.written.clear()
            await trainer.release()
            self.assertEqual(self.kickr.written, [])
            await trainer.take_control()
            await trainer.set_weight(83)
            await trainer.set_grade(0)
            self.assertEqual(self.kickr.written, ["20 ee fc", "43 6c 20 04 00 90 01", "46 00 80"])

    async def test_a_kickr_that_cannot_reset_is_still_left_flat(self):
        with self.assertLogs(kickr.LOG, "WARNING") as logs:
            async with kickr.Kickr(lambda _: None, lambda: None) as trainer:
                self.kickr.no_reset = True
                await trainer.take_control()
        self.assertIn("Could not reset", logs.output[0])
        self.assertEqual(self.kickr.written[-2:], ["46 00 80", "00"])
        self.assertFalse(self.kickr.is_connected)

    async def test_refused_commands_are_reported(self):
        async with kickr.Kickr(lambda _: None, lambda: None) as trainer:
            self.kickr.status = 0x02
            with self.assertLogs(kickr.LOG, "WARNING") as logs:
                await trainer.set_wheel(1000)
        self.assertIn("refused", logs.output[0])

    async def test_telemetry(self):
        seen = []
        telemetry = Telemetry(power=200, cadence=90, speed=30)
        async with kickr.Kickr(seen.append, lambda: None):
            notify = self.kickr.callbacks[ftms.INDOOR_BIKE_DATA]
            notify(None, bytearray(ftms.encode_indoor_bike_data(telemetry)))
            with self.assertLogs(kickr.LOG, "WARNING"):
                notify(None, bytearray(b"\x44"))
        self.assertEqual(seen, [telemetry])

    async def test_a_kickr_that_is_not_there(self):
        self.kickr.found = False
        with self.assertRaisesRegex(TrainerNotFound, "plugged in"):
            await kickr.Kickr(lambda _: None, lambda: None).__aenter__()

    async def test_lets_go_of_a_connection_it_cannot_use(self):
        with (
            patch.object(self.kickr, "start_notify", side_effect=kickr.BleakError("not found")),
            self.assertRaises(kickr.BleakError),
        ):
            await kickr.Kickr(lambda _: None, lambda: None).__aenter__()
        self.assertEqual((self.kickr.connections, self.kickr.is_connected), (1, False))

    async def test_a_command_without_an_answer_does_not_stop_the_ride(self):
        self.kickr.answers = False
        with patch.object(kickr, "ACK_SECONDS", 0.01), self.assertLogs(kickr.LOG, "WARNING") as logs:
            async with kickr.Kickr(lambda _: None, lambda: None) as trainer:
                await trainer.set_wheel(1000)
                await trainer.set_wheel(1100)
        self.assertEqual(self.kickr.written, ["48 10 27", "48 f8 2a"])
        self.assertIn("did not confirm", logs.output[0])

    def test_recognises_the_right_trainer(self):
        def matches(name, address=None, advertised=None):
            device = SimpleNamespace(name=name, address="AA:BB")
            trainer = kickr.Kickr(None, None, address=address)
            return trainer._matches(device, SimpleNamespace(local_name=advertised))

        self.assertTrue(matches("Wahoo KICKR 8C91"))
        self.assertTrue(matches(None, advertised="KICKR CORE"))
        self.assertFalse(matches("Zwift Click"))
        self.assertFalse(matches(None))
        self.assertTrue(matches("Zwift Click", address="aa:bb"))  # an address wins over a name
        self.assertFalse(matches("Wahoo KICKR 8C91", address="CC:DD"))
