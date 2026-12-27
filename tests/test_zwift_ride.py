"""Plays parts of a recorded Zwift ride back to the app, with a pretend KICKR behind it.

The installed app logs what it understood from Zwift, not the raw messages. The messages are
made again from that, so unlike the Rouvy ride this one cannot show a change in what Zwift
itself sends. The greeting is what Zwift sent when it first connected.
"""

import asyncio
import re
import unittest
from pathlib import Path

from virtual_gear_bridge import zwift
from virtual_gear_bridge.apps.zwift import ZWIFT
from virtual_gear_bridge.bridge import Bridge
from virtual_gear_bridge.dircon import Message
from virtual_gear_bridge.gears import PhysicalGear
from virtual_gear_bridge.kickr import Kickr
from virtual_gear_bridge.virtual_trainer import VirtualTrainer

from .pretend import TIMEOUT, PretendApp, PretendKickr

RECORDING = Path(__file__).with_name("recordings") / "zwift-ride.txt"
GREETING = "52 69 64 65 4f 6e 02 04", "41 08 05", "00 08 00", "00 08 10"


class ZwiftRideTests(unittest.IsolatedAsyncioTestCase):
    async def test_ride_goes_as_recorded(self):
        asyncio.get_running_loop().set_debug(False)  # it makes this much slower
        text = RECORDING.read_text("utf-8")
        gear = PhysicalGear.parse(re.search(r"gear=(\w+)", text)[1])
        self.kickr, self.zwift = PretendKickr(), PretendApp()
        with self.kickr.plugged_in():
            bridge = Bridge(Kickr, gear)
            trainer = VirtualTrainer(ZWIFT, bridge.handle, address="127.0.0.1", port=0)
            await trainer.start(advertise=False)
            running = asyncio.create_task(bridge.run())
            await self.zwift.connect(trainer.server.port)
            try:
                for message in GREETING:
                    payload = zwift.CONTROL.bytes + bytes.fromhex(message)
                    self.assertEqual(await self.zwift.request(Message.WRITE, payload), 0)
                await self.zwift.reported(zwift.RESPONSE, b"RideOn\x02\x00")
                wheel, hill, weight = 2070, 0, None
                for line in text.splitlines():
                    if line.startswith("#"):
                        continue
                    command = line.split(" ", 1)[1]
                    values = [float(value) for value in re.findall(r"=(-?[\d.]+)", command)]
                    if command.startswith("SetWeight"):
                        await self.zwift.weigh(*values)
                        weight = sum(values)
                    elif command.startswith("SetGrade"):
                        await self.zwift.climb(*values)
                        hill = values[0]
                    else:
                        self.zwift.notified.clear()
                        await self.zwift.shift(*values)
                        await self.zwift.reported(zwift.RESPONSE, self.confirmation(*values))
                        wheel = 2070 * values[0] / (39 / 14)
                    await self.kickr_has(wheel, hill, weight, line)
            finally:
                running.cancel()
                await asyncio.gather(running, return_exceptions=True)
                self.zwift.leave()
                await trainer.close()

    @staticmethod
    def confirmation(ratio):
        """Zwift is told which gear was set, in its own units."""
        gear = zwift.encode_fields((8, round(ratio * 10000)))
        return b"\x3c" + zwift.encode_fields((1, 520), (2, zwift.encode_fields((1, gear))))

    async def kickr_has(self, wheel, hill, weight, line):
        """Calculated here again, so a mistake in the app is not repeated in its test."""
        expected = {
            0x48: round(wheel * 10),  # 0.1 mm
            0x46: round((hill / 100 + 1) * 65535 / 2),
            0x43: round(weight * 100),  # 0.01 kg
        }

        def last():
            sent = (bytes.fromhex(command) for command in self.kickr.written)
            return {data[0]: int.from_bytes(data[1:3], "little") for data in sent}

        try:
            async with asyncio.timeout(TIMEOUT):
                while not expected.items() <= last().items():
                    await asyncio.sleep(0)
        except TimeoutError:
            self.fail(f"{line}: the KICKR should have {expected}, but has {last()}")
