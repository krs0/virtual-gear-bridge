"""Stand-ins for what a test cannot have: a KICKR, a training app and the app's window.

They sit at the outermost edges (Bluetooth, the network, the browser), so everything in
between is the real code.
"""

import asyncio
import contextlib
import json
from types import SimpleNamespace
from unittest.mock import patch

from virtual_gear_bridge import ftms, kickr, zwift
from virtual_gear_bridge.dircon import Message, encode_packet

TIMEOUT = 5


class PretendKickr:
    """Stands in for Bluetooth. Keeps every command, and confirms them unless told not to."""

    def __init__(self, *, answers=True):
        self.answers = answers
        self.status = 0x01  # accepted
        self.no_reset = False
        self.found = True  # by a Bluetooth scan
        self.is_connected = False
        self.connections = 0
        self.written = []
        self.callbacks = {}
        self.asked = None  # where the last command went

    def plugged_in(self):
        """Within this, the app's Bluetooth finds this KICKR."""

        async def find(*_, **__):
            return SimpleNamespace(name="KICKR 1234", address="AA:BB") if self.found else None

        def client(_device, disconnected_callback):
            self._disconnected = disconnected_callback
            return self

        both = contextlib.ExitStack()
        both.enter_context(patch.object(kickr.BleakScanner, "find_device_by_filter", find))
        both.enter_context(patch.object(kickr, "BleakClient", client))
        return both

    async def connect(self):
        self.is_connected = True
        self.connections += 1

    async def disconnect(self):
        self.is_connected = False

    async def start_notify(self, characteristic, callback):
        self.callbacks[characteristic] = callback

    async def write_gatt_char(self, characteristic, command, response):
        self.written.append(command.hex(" "))
        self.asked = characteristic
        if characteristic == ftms.CONTROL_POINT and self.no_reset:
            raise kickr.BleakError("not permitted")
        if self.answers:
            kind = 0x80 if characteristic == ftms.CONTROL_POINT else 0x01
            self.answer([kind, command[0], self.status])

    def answer(self, data):
        self.callbacks[self.asked](None, bytearray(data))

    def report(self, telemetry):
        data = ftms.encode_indoor_bike_data(telemetry)
        self.callbacks[ftms.INDOOR_BIKE_DATA](None, bytearray(data))

    def drop(self):
        self.is_connected = False
        self._disconnected(self)


class PretendApp:
    """Rouvy or Zwift: talks to the app over a real socket."""

    async def connect(self, port):
        self.reader, self.writer = await asyncio.open_connection("127.0.0.1", port)
        self.notified = []  # (characteristic, value), as bytes

    async def receive(self):
        header = await asyncio.wait_for(self.reader.readexactly(6), TIMEOUT)
        return header, await self.reader.readexactly(int.from_bytes(header[4:]))

    async def request(self, message, payload=b""):
        """Returns the status. What the trainer reports in between is kept."""
        self.writer.write(encode_packet(message, 1, payload))
        while True:
            header, answer = await self.receive()
            if header[1] == message:
                return header[3]
            self.notified.append((answer[:16], answer[16:]))

    async def subscribe(self, characteristic):
        assert await self.request(Message.SUBSCRIBE, characteristic.bytes + b"\1\1") == 0

    async def _command(self, field, *values):
        body = b"\x04" + zwift.encode_fields((field, zwift.encode_fields(*values)))
        assert await self.request(Message.WRITE, zwift.CONTROL.bytes + body) == 0

    async def shift(self, ratio):
        await self._command(5, (2, round(ratio * 10000)))

    async def climb(self, percent):
        grade = round(percent * 100)
        await self._command(4, (2, grade * 2 if grade >= 0 else -grade * 2 - 1))  # zigzag

    async def weigh(self, rider, bike):
        await self._command(5, (4, round(bike * 100)), (5, round(rider * 100)))

    async def reported(self, characteristic, value):
        """Waits until the trainer reports this."""
        async with asyncio.timeout(TIMEOUT):
            while (characteristic.bytes, value) not in self.notified:
                _, answer = await self.receive()
                self.notified.append((answer[:16], answer[16:]))

    def leave(self):
        self.writer.close()


class PretendWindow:
    """The browser: reads the live state and sends changes, over HTTP like the real page."""

    def __init__(self):
        self.opened, self.closed = asyncio.Event(), asyncio.Event()

    async def show(self, window):
        """Takes the place of `Window.show`, which starts Edge."""
        self.url = window.url
        self._host, port = self.url.removeprefix("http://").split(":")
        self._port = int(port)
        self.opened.set()
        await self.closed.wait()

    async def request(self, line, body="", **headers):
        headers = {"Host": f"{self._host}:{self._port}", "Content-Length": len(body)} | headers
        reader, writer = await asyncio.open_connection(self._host, self._port)
        head = "".join(f"{name}: {value}\r\n" for name, value in headers.items())
        writer.write(f"{line} HTTP/1.1\r\n{head}\r\n{body}".encode())
        return reader, writer

    async def page(self):
        reader, writer = await self.request("GET /")
        page = await asyncio.wait_for(reader.read(), TIMEOUT)
        writer.close()
        return page.decode()

    async def change(self, **values):
        """Returns the HTTP status."""
        reader, writer = await self.request("POST /change", json.dumps(values), Origin=self.url)
        status = await asyncio.wait_for(reader.readline(), TIMEOUT)
        writer.close()
        return int(status.split()[1])

    async def until(self, **expected):
        """Waits until the window shows this, and returns all it shows then."""
        reader, writer = await self.request("GET /state")
        state = None
        try:
            async with asyncio.timeout(TIMEOUT):
                await reader.readuntil(b"\r\n\r\n")
                while True:
                    state = json.loads((await reader.readuntil(b"\n\n")).removeprefix(b"data: "))
                    if all(state[key] == value for key, value in expected.items()):
                        return state
        except TimeoutError:
            raise AssertionError(f"never showed {expected}, but {state}") from None
        finally:
            writer.close()
