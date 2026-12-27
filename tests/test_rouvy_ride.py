"""Plays parts of a recorded Rouvy ride back to the app, with a pretend KICKR behind it.

The recording holds lines from the log of that ride (`virtual_gear_bridge -v app`): what
Rouvy wrote, what it was answered, what the KICKR was sent, and what the KICKR answered.
They are played in the order of the log, so the KICKR is as busy as it was on the ride.
"""

import asyncio
import re
import unittest
from pathlib import Path
from uuid import UUID

from virtual_gear_bridge import ftms, wahoo
from virtual_gear_bridge.apps.rouvy import ROUVY
from virtual_gear_bridge.bridge import Bridge
from virtual_gear_bridge.dircon import Message
from virtual_gear_bridge.gears import PhysicalGear
from virtual_gear_bridge.kickr import Kickr
from virtual_gear_bridge.virtual_trainer import VirtualTrainer

from .pretend import PretendApp, PretendKickr

RECORDING = Path(__file__).with_name("recordings") / "rouvy-ride.txt"


async def settle():
    for _ in range(50):  # nothing here waits for a clock, only for its turn
        await asyncio.sleep(0)


class RouvyRideTests(unittest.IsolatedAsyncioTestCase):
    async def test_ride_goes_as_recorded(self):
        asyncio.get_running_loop().set_debug(False)  # it makes this ten times slower
        text = RECORDING.read_text("utf-8")
        gear = PhysicalGear.parse(re.search(r"gear=(\w+)", text)[1])
        # The serial number follows from the address, which is another one here.
        self.serial = re.search(r"serial=(\w+)", text)[1].encode()
        self.kickr = PretendKickr(answers=False)  # its real answers are in the recording
        with self.kickr.plugged_in():
            bridge = Bridge(Kickr, gear)
            trainer = VirtualTrainer(ROUVY, bridge.handle, address="127.0.0.1", port=0)
            await trainer.start(advertise=False)
            running = asyncio.create_task(bridge.run())
            self.trainer, self.rouvy = trainer, PretendApp()
            await self.rouvy.connect(trainer.server.port)
            try:
                for line in text.splitlines():
                    if not line.startswith("#"):
                        await self.play(line)
                        await settle()
                self.assertEqual(self.kickr.written, [])  # nothing the ride did not have
            finally:
                self.kickr.is_connected = False  # nobody answers any more
                running.cancel()
                await asyncio.gather(running, return_exceptions=True)
                await trainer.close()

    async def play(self, line):
        _, event = line.split(" ", 1)
        if event == "App disconnected":
            self.rouvy.leave()
            async with asyncio.timeout(5):
                while self.trainer.server.has_clients:
                    await asyncio.sleep(0.001)
        elif match := re.fullmatch(r"KICKR <- (.+)", event):
            await settle()
            self.assertTrue(self.kickr.written, f"never sent: {line}")
            self.assertEqual(self.kickr.written.pop(0), match[1], line)
        elif match := re.fullmatch(r"KICKR -> (FTMS )?(.+)", event):
            self.assertIs(self.kickr.asked, ftms.CONTROL_POINT if match[1] else wahoo.CONTROL, line)
            self.kickr.answer(bytes.fromhex(match[2]))
        elif match := re.fullmatch(r"-> notify (\S+) (.+)", event):
            header, payload = await self.rouvy.receive()
            self.assertEqual(header[1], Message.NOTIFICATION, line)
            payload = payload.replace(self.trainer.identity.serial.encode(), self.serial)
            self.assertEqual(payload, UUID(match[1]).bytes + bytes.fromhex(match[2]), line)
        else:
            message, payload = re.fullmatch(r"<- (\w\w) ?(.*)", event).groups()
            status = await self.rouvy.request(int(message, 16), bytes.fromhex(payload))
            self.assertEqual((status, self.rouvy.notified), (0, []), line)


if __name__ == "__main__":
    unittest.main()
