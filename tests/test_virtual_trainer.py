import asyncio
import struct
import unittest

from virtual_gear_bridge import ftms, zwift
from virtual_gear_bridge.apps.rouvy import ROUVY, identity_for
from virtual_gear_bridge.dircon import encode_packet
from virtual_gear_bridge.model import SetGearRatio, SetGrade, Telemetry
from virtual_gear_bridge.virtual_trainer import VirtualTrainer


class IdentityTests(unittest.TestCase):
    def test_identity_follows_the_address(self):
        identity = identity_for("192.168.1.16", ROUVY.trainer_name)
        self.assertEqual(identity.name, "KICKR V5 Virtual")
        self.assertEqual((identity.serial, identity.mac), ("34535", "24:DC:C3:E3:86:E7"))
        self.assertNotEqual(identity.mac, identity_for("192.168.1.4", ROUVY.trainer_name).mac)

    def test_custom_name_is_another_trainer(self):
        identity = identity_for("10.0.0.1", "Mine")
        self.assertEqual(identity.name, "Mine")
        self.assertNotEqual(identity.mac, identity_for("10.0.0.1", ROUVY.trainer_name).mac)
        self.assertEqual(identity, identity_for("10.0.0.1", "Mine"))


class VirtualTrainerTests(unittest.IsolatedAsyncioTestCase):
    """Talks to the trainer over a real socket, the way Rouvy does."""

    async def asyncSetUp(self):
        self.commands = []
        self.trainer = VirtualTrainer(ROUVY, self.commands.append, address="127.0.0.1", port=0)
        await self.trainer.start(advertise=False)
        self.reader, self.writer = await asyncio.open_connection(
            "127.0.0.1", self.trainer.server.port
        )

    async def asyncTearDown(self):
        self.writer.close()
        await asyncio.wait_for(self.trainer.close(), 5)

    async def receive(self):
        header = await asyncio.wait_for(self.reader.readexactly(6), 5)
        _, message, sequence, status, length = struct.unpack(">BBBBH", header)
        return message, sequence, status, await self.reader.readexactly(length)

    async def request(self, message, payload=b"", sequence=1):
        self.writer.write(encode_packet(message, sequence, payload))
        return await self.receive()

    async def subscribe(self, uuid):
        # Rouvy sends two bytes after the UUID
        self.assertEqual(
            await self.request(5, uuid.bytes + b"\x01\x01"), (5, 1, 0, uuid.bytes)
        )

    async def test_discovery(self):
        services = ftms.FITNESS_MACHINE.bytes + ftms.CYCLING_POWER.bytes + zwift.SERVICE.bytes
        self.assertEqual(await self.request(1, sequence=7), (1, 7, 0, services))
        _, _, status, listing = await self.request(2, zwift.SERVICE.bytes)
        self.assertEqual(status, 0)
        self.assertEqual(
            listing,
            zwift.SERVICE.bytes
            + zwift.CONTROL.bytes + b"\x02"
            + zwift.RIDING_DATA.bytes + b"\x04"
            + zwift.RESPONSE.bytes + b"\x08",
        )
        _, _, _, feature = await self.request(3, ftms.FEATURE.bytes)
        self.assertEqual(feature[16:], bytes.fromhex("835400000ce00000"))
        self.assertEqual(await self.request(7), (7, 1, 0, b""))

    async def test_errors(self):
        unknown = ftms.bluetooth_uuid(0xFFFF).bytes
        for message, payload, status in (
            (0x55, b"", 1),
            (2, b"short", 2),
            (2, unknown, 3),
            (3, unknown, 4),
            (3, ftms.CONTROL_POINT.bytes, 5),
            (4, ftms.CONTROL_POINT.bytes, 6),
        ):
            with self.subTest(message=message, status=status):
                self.assertEqual(await self.request(message, payload), (message, 1, status, b""))

    async def test_shift_is_acknowledged_then_confirmed(self):
        await self.subscribe(zwift.RESPONSE)
        shift = zwift.CONTROL.bytes + bytes.fromhex("042a0410c0bb01")
        self.assertEqual(await self.request(4, shift), (4, 1, 0, zwift.CONTROL.bytes))
        message, _, _, payload = await self.receive()
        self.assertEqual((message, payload[:16]), (6, zwift.RESPONSE.bytes))
        self.assertEqual(self.commands, [SetGearRatio(2.4)])

    async def test_greeting_is_answered_without_a_subscription(self):
        await self.request(4, zwift.CONTROL.bytes + b"RideOn\x02\x04")
        _, _, _, payload = await self.receive()
        self.assertEqual(payload, zwift.RESPONSE.bytes + b"RideOn\x02\x00")

    async def test_grade_over_ftms(self):
        await self.subscribe(ftms.CONTROL_POINT)
        await self.request(4, ftms.CONTROL_POINT.bytes + bytes.fromhex("11 0000 f401 28 33"))
        self.assertEqual((await self.receive())[3], ftms.CONTROL_POINT.bytes + b"\x80\x11\x01")
        self.assertEqual(self.commands, [SetGrade(5)])

    async def test_telemetry_reaches_only_subscribed_characteristics(self):
        await self.subscribe(ftms.INDOOR_BIKE_DATA)
        telemetry = Telemetry(power=200, cadence=90, speed=30)
        await self.trainer.publish(telemetry)
        _, _, _, payload = await self.receive()
        self.assertEqual(
            payload, ftms.INDOOR_BIKE_DATA.bytes + ftms.encode_indoor_bike_data(telemetry)
        )
        self.assertEqual((await self.request(7))[0], 7)  # nothing else was queued

    async def test_road_goes_flat_when_the_app_leaves(self):
        await self.request(7)
        self.writer.close()
        async with asyncio.timeout(5):
            while not self.commands:
                await asyncio.sleep(0.01)
        self.assertEqual(self.commands, [SetGrade(0)])
