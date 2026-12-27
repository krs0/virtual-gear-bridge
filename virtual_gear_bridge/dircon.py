"""Wahoo DirCon: GATT services served over TCP and announced with mDNS.

Knows nothing about trainers. Requests carry a six-byte header (version,
message id, sequence, response code, big-endian length), then usually a UUID.
"""

import asyncio
import logging
import socket
import struct
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import IntEnum, IntFlag
from uuid import UUID

from zeroconf import IPVersion, ServiceInfo
from zeroconf.asyncio import AsyncZeroconf

LOG = logging.getLogger(__name__)

SERVICE_TYPE = "_wahoo-fitness-tnp._tcp.local."
MAX_PAYLOAD = 4096
_HEADER = struct.Struct(">BBBBH")


class Message(IntEnum):
    DISCOVER_SERVICES = 0x01
    DISCOVER_CHARACTERISTICS = 0x02
    READ = 0x03
    WRITE = 0x04
    SUBSCRIBE = 0x05
    NOTIFICATION = 0x06
    KEEP_ALIVE = 0x07  # undocumented; Rouvy sends it repeatedly once connected


class Status(IntEnum):
    OK = 0
    UNKNOWN_MESSAGE = 1
    UNEXPECTED_ERROR = 2
    SERVICE_NOT_FOUND = 3
    CHARACTERISTIC_NOT_FOUND = 4
    NOT_SUPPORTED = 5
    WRITE_FAILED = 6


class Property(IntFlag):
    READ = 0x01
    WRITE = 0x02
    NOTIFY = 0x04
    INDICATE = 0x08


@dataclass(frozen=True)
class Characteristic:
    uuid: UUID
    properties: Property
    value: bytes = b""


@dataclass(frozen=True)
class Service:
    uuid: UUID
    characteristics: tuple[Characteristic, ...]


@dataclass(frozen=True)
class Identity:
    name: str
    serial: str
    mac: str
    advertised_uuids: tuple[str, ...]


# Notifications to send to the writing client, after its write is acknowledged.
Replies = Iterable[tuple[UUID, bytes]]
WriteHandler = Callable[[UUID, bytes], Replies]


def encode_packet(message: int, sequence: int, payload: bytes = b"", status: int = 0) -> bytes:
    return _HEADER.pack(1, message, sequence, status, len(payload)) + payload


def local_ipv4_address() -> str:
    """The address of the interface that holds the default route. Sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("8.8.8.8", 80))
        except OSError as error:
            raise RuntimeError("No local network found; pass --address") from error
        return probe.getsockname()[0]


class DirconServer:
    def __init__(
        self,
        services: Iterable[Service],
        on_write: WriteHandler,
        on_idle: Callable[[], None] = lambda: None,
        *,
        address: str,
        port: int,
    ):
        self.address = address
        self.port = port
        self._services = {service.uuid: service for service in services}
        self._characteristics = {
            characteristic.uuid: characteristic
            for service in self._services.values()
            for characteristic in service.characteristics
        }
        self._on_write = on_write
        self._on_idle = on_idle  # the last client left
        self._clients: dict[asyncio.StreamWriter, set[UUID]] = {}
        self._server: asyncio.Server | None = None
        self._zeroconf: AsyncZeroconf | None = None

    @property
    def has_clients(self) -> bool:
        return bool(self._clients)

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._serve_client, self.address, self.port)
        self.port = self._server.sockets[0].getsockname()[1]
        LOG.info("Listening on %s:%d", self.address, self.port)

    async def advertise(self, identity: Identity) -> None:
        self._zeroconf = AsyncZeroconf(interfaces=[self.address], ip_version=IPVersion.V4Only)
        await self._zeroconf.async_register_service(
            ServiceInfo(
                SERVICE_TYPE,
                f"{identity.name}.{SERVICE_TYPE}",
                addresses=[socket.inet_aton(self.address)],
                port=self.port,
                properties={
                    "mac-address": identity.mac,
                    "serial-number": identity.serial,
                    "ble-service-uuids": ",".join(identity.advertised_uuids),
                },
                server=f"{identity.name.replace(' ', '-')}.local.",
            ),
            strict=False,  # Wahoo's service type is longer than mDNS allows
        )
        LOG.info("Advertising %r", identity.name)

    async def close(self) -> None:
        if self._zeroconf:
            await self._zeroconf.async_unregister_all_services()
            await self._zeroconf.async_close()
            self._zeroconf = None
        if self._server:
            self._server.close()
            for writer in list(self._clients):
                writer.close()
            await self._server.wait_closed()
            self._server = None

    async def notify(self, characteristic: UUID, value: bytes) -> None:
        """Send a value to every subscribed client."""
        for writer in list(self._clients):
            try:
                await self._notify_client(writer, characteristic, value)
            except OSError:
                writer.close()  # its serving task notices and cleans up

    async def _notify_client(
        self, writer: asyncio.StreamWriter, characteristic: UUID, value: bytes
    ) -> None:
        if characteristic in self._clients.get(writer, ()):
            await self._send_value(writer, characteristic, value)

    @staticmethod
    async def _send_value(writer: asyncio.StreamWriter, characteristic: UUID, value: bytes) -> None:
        writer.write(encode_packet(Message.NOTIFICATION, 0, characteristic.bytes + value))
        await writer.drain()

    async def _serve_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        peer = writer.get_extra_info("peername")
        if peer[0] not in ("127.0.0.1", self.address):
            LOG.warning("Refused %s: only apps on this computer may control the trainer", peer[0])
            writer.close()
            return
        subscriptions = self._clients[writer] = set()
        LOG.info("App connected from %s:%d", *peer)
        try:
            while True:
                version, message, sequence, _, length = _HEADER.unpack(
                    await reader.readexactly(_HEADER.size)
                )
                if version != 1 or length > MAX_PAYLOAD:
                    LOG.warning("Dropping client: not a DirCon request")
                    break
                payload = await reader.readexactly(length)
                LOG.debug("<- %02x %s", message, payload.hex(" "))
                status, response, replies = self._respond(message, payload, subscriptions)
                if status:
                    LOG.warning(
                        "Request %02x failed (%s): %s", message, status.name, payload.hex(" ")
                    )
                writer.write(encode_packet(message, sequence, response, status))
                await writer.drain()
                for characteristic, value in replies:
                    LOG.debug("-> notify %s %s", characteristic, value.hex(" "))
                    # Zwift waits for these without having subscribed to them.
                    await self._send_value(writer, characteristic, value)
        except (asyncio.IncompleteReadError, OSError):
            pass
        finally:
            del self._clients[writer]
            writer.close()
            LOG.info("App disconnected")
            if not self._clients:
                self._on_idle()

    def _respond(
        self, message: int, payload: bytes, subscriptions: set[UUID]
    ) -> tuple[Status, bytes, Replies]:
        if message == Message.DISCOVER_SERVICES:
            return Status.OK, b"".join(uuid.bytes for uuid in self._services), ()
        if message == Message.KEEP_ALIVE:
            return Status.OK, b"", ()
        if message not in (
            Message.DISCOVER_CHARACTERISTICS,
            Message.READ,
            Message.WRITE,
            Message.SUBSCRIBE,
        ):
            return Status.UNKNOWN_MESSAGE, b"", ()
        if len(payload) < 16:
            return Status.UNEXPECTED_ERROR, b"", ()

        uuid, data = UUID(bytes=payload[:16]), payload[16:]
        if message == Message.DISCOVER_CHARACTERISTICS:
            service = self._services.get(uuid)
            if service is None:
                return Status.SERVICE_NOT_FOUND, b"", ()
            listing = b"".join(c.uuid.bytes + bytes([c.properties]) for c in service.characteristics)
            return Status.OK, uuid.bytes + listing, ()

        characteristic = self._characteristics.get(uuid)
        if characteristic is None:
            return Status.CHARACTERISTIC_NOT_FOUND, b"", ()
        if message == Message.READ:
            if not characteristic.properties & Property.READ:
                return Status.NOT_SUPPORTED, b"", ()
            return Status.OK, uuid.bytes + characteristic.value, ()
        if message == Message.SUBSCRIBE:
            if not characteristic.properties & (Property.NOTIFY | Property.INDICATE):
                return Status.NOT_SUPPORTED, b"", ()
            if not data:  # Rouvy sends two bytes here; only the first matters
                return Status.UNEXPECTED_ERROR, b"", ()
            (subscriptions.add if data[0] else subscriptions.discard)(uuid)
            return Status.OK, uuid.bytes, ()

        if not characteristic.properties & Property.WRITE:
            return Status.NOT_SUPPORTED, b"", ()
        try:
            return Status.OK, uuid.bytes, self._on_write(uuid, data)
        except ValueError as error:
            LOG.warning("Bad write to %s: %s", uuid, error)
            return Status.WRITE_FAILED, b"", ()
