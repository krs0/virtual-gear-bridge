"""Plays parts of a recorded Rouvy ride back to the app, with a pretend KICKR behind it.

The recording holds lines from the log of that ride (`virtual_gear_bridge -v app`): what
Rouvy wrote, what it was answered, and what the KICKR was sent.
"""

import asyncio
import re
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import UUID

from virtual_gear_bridge import kickr
from virtual_gear_bridge.apps.rouvy import ROUVY
from virtual_gear_bridge.bridge import Bridge
from virtual_gear_bridge.dircon import Message, encode_packet
from virtual_gear_bridge.gears import PhysicalGear
from virtual_gear_bridge.kickr import Kickr
from virtual_gear_bridge.virtual_trainer import VirtualTrainer

RECORDING = Path(__file__).with_name("recordings") / "rouvy-ride.txt"


class PretendKickr:
    """Stands in for BleakClient: accepts every command and remembers it."""

    name, address, is_connected = "KICKR", "", True

    def __init__(self):
        self.written = []

    async def connect(self):
        pass

    async def disconnect(self):
        self.is_connected = False

    async def start_notify(self, characteristic, callback):
        if characteristic == kickr.wahoo.CONTROL:
            self.confirm = callback

    async def write_gatt_char(self, _, command, response):
        self.written.append(command.hex(" "))
        self.confirm(None, bytearray([1, command[0], 1]))


async def settle():
    for _ in range(50):  # nothing here waits for a clock, only for its turn
        await asyncio.sleep(0)


class RouvyRideTests(unittest.IsolatedAsyncioTestCase):
    async def test_ride_gives_the_same_answers_and_kickr_commands(self):
        asyncio.get_running_loop().set_debug(False)  # it makes this ten times slower
        text = RECORDING.read_text("utf-8")
        sent = re.findall(r"^\S+ KICKR <- (.+)$", text, re.M)
        gear = PhysicalGear.parse(re.search(r"gear=(\w+)", text)[1])
        pretend = PretendKickr()
        find = AsyncMock(return_value=pretend)
        with (
            patch.object(kickr.BleakScanner, "find_device_by_filter", find),
            patch.object(kickr, "BleakClient", lambda *_, **__: pretend),
        ):
            bridge = Bridge(Kickr, gear)
            trainer = VirtualTrainer(ROUVY, bridge.handle, address="127.0.0.1", port=0)
            await trainer.start(advertise=False)
            running = asyncio.create_task(bridge.run())
            try:
                await settle()
                await self.play_rouvy(text, trainer)
                await settle()
                self.assertEqual(pretend.written, sent)
            finally:
                running.cancel()
                await asyncio.gather(running, return_exceptions=True)
                await trainer.close()

    async def play_rouvy(self, text, trainer):
        """Send what Rouvy sent, one by one, and compare the answers."""
        # The serial number follows from the address, which is another one here.
        serial = re.search(r"serial=(\w+)", text)[1].encode()
        reader, writer = await asyncio.open_connection("127.0.0.1", trainer.server.port)

        async def receive():
            header = await asyncio.wait_for(reader.readexactly(6), 5)
            return header, await reader.readexactly(int.from_bytes(header[4:]))

        for line in text.splitlines():
            if match := re.match(r"(\S+) <- (\w\w) ?(.*)$", line):
                message = int(match[2], 16)
                writer.write(encode_packet(message, 1, bytes.fromhex(match[3])))
                header, _ = await receive()
                self.assertEqual((header[1], header[3]), (message, 0), line)
                await settle()
            elif match := re.match(r"(\S+) -> notify (\S+) (.+)$", line):
                header, payload = await receive()
                payload = payload.replace(trainer.identity.serial.encode(), serial)
                self.assertEqual(header[1], Message.NOTIFICATION, line)
                self.assertEqual(payload, UUID(match[2]).bytes + bytes.fromhex(match[3]), line)
        writer.close()
        async with asyncio.timeout(5):
            while trainer.server.has_clients:
                await asyncio.sleep(0.01)


if __name__ == "__main__":
    unittest.main()
