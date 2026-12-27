import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from virtual_gear_bridge import dircon
from virtual_gear_bridge.apps import APPS
from virtual_gear_bridge.dircon import DirconServer, encode_packet


class DirconServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.idle = MagicMock()
        self.server = DirconServer([], MagicMock(), self.idle, address="127.0.0.1", port=0)
        await self.server.start()
        self.addAsyncCleanup(self.server.close)

    async def connect(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.server.port)
        self.addCleanup(writer.close)
        return reader, writer

    async def test_a_client_that_talks_nonsense_is_dropped(self):
        for nonsense in (b"GET / HTTP/1.1\r\n\r\n", encode_packet(1, 1)[:4] + b"\xff\xff"):
            reader, writer = await self.connect()
            with self.assertLogs(dircon.LOG, "WARNING"):
                writer.write(nonsense)
                with self.assertRaises((asyncio.IncompleteReadError, ConnectionError)):
                    await asyncio.wait_for(reader.readexactly(1), 5)

    async def test_only_the_last_client_to_leave_counts(self):
        clients = [await self.connect() for _ in range(2)]
        for reader, writer in clients:
            writer.write(encode_packet(7, 1))
            await reader.readexactly(6)
        for (_, writer), calls in zip(clients, (0, 1)):
            writer.close()
            async with asyncio.timeout(5):
                while len(self.server._clients) > 1 - calls:
                    await asyncio.sleep(0.001)
            self.assertEqual(self.idle.call_count, calls)

    async def test_other_computers_are_refused(self):
        writer = MagicMock()
        writer.get_extra_info.return_value = ("192.168.1.99", 50000)
        with self.assertLogs(dircon.LOG, "WARNING"):
            await self.server._serve_client(MagicMock(), writer)
        writer.close.assert_called_once()
        self.assertFalse(self.server.has_clients)

    async def test_a_client_that_vanished_does_not_stop_the_others(self):
        gone, well = MagicMock(), MagicMock(drain=AsyncMock())
        gone.drain = AsyncMock(side_effect=ConnectionResetError)
        uuid = UUID(int=1)
        self.server._clients = {gone: {uuid}, well: {uuid}}
        await self.server.notify(uuid, b"\x01")
        gone.close.assert_called_once()
        well.write.assert_called_once()
        self.server._clients = {}

    async def test_what_is_announced_on_the_network(self):
        for app in APPS.values():
            with self.subTest(app=app.key), patch.object(dircon, "AsyncZeroconf") as zeroconf:
                network = zeroconf.return_value = AsyncMock()
                identity = app.identity("127.0.0.1", app.trainer_name)
                await self.server.advertise(identity)
                info = network.async_register_service.call_args.args[0]
                self.assertEqual(info.name, f"{app.trainer_name}._wahoo-fitness-tnp._tcp.local.")
                self.assertEqual(info.port, self.server.port)
                self.assertEqual(info.properties[b"mac-address"], identity.mac.encode())
                self.assertIn(b"1826", info.properties[b"ble-service-uuids"])
                await self.server.close()
                network.async_unregister_all_services.assert_awaited_once()
                await self.server.start()


class AddressTests(unittest.TestCase):
    def test_no_network_is_said_plainly(self):
        with patch.object(dircon.socket, "socket") as socket:
            socket.return_value.__enter__.return_value.connect.side_effect = OSError
            with self.assertRaisesRegex(RuntimeError, "No local network"):
                dircon.local_ipv4_address()
