"""Virtual shifting in Rouvy for a Wahoo KICKR V5."""

import argparse
import asyncio
import ctypes
import errno
import logging
import sys
import tempfile
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path

from . import settings
from .bridge import Bridge
from .dircon import local_ipv4_address
from .gears import PhysicalGear
from .kickr import Kickr
from .model import Command, SetGearRatio, SetGrade, SetPower, Telemetry
from .virtual_trainer import DEFAULT_NAME, DEFAULT_PORT, VirtualTrainer
from .window import Window

LOG = logging.getLogger("virtual_gear_bridge")
PUBLISH_SECONDS = 0.25
APP_NAME = "Virtual Gear Bridge"
LOG_FILE = Path(tempfile.gettempdir(), "virtual-gear-bridge.log")  # used without a terminal


async def run_virtual(args: argparse.Namespace) -> None:
    def show(command: Command) -> None:
        LOG.info("%s", command)

    LOG.warning("Connection test only: no KICKR is connected, so do not ride")
    async with _virtual_trainer(args, show) as trainer:
        await _publish(trainer, Telemetry)


async def run_kickr(args: argparse.Namespace) -> None:
    bridge = _bridge(args)
    bridge.handle(SetGrade(args.grade))
    bridge.handle(SetGearRatio(args.ratio))

    async def show() -> None:
        while True:
            await asyncio.sleep(1)
            if t := bridge.telemetry:
                LOG.info("%4d W  %3.0f rpm  %4.1f km/h", t.power, t.cadence, t.speed)

    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(bridge.run())
        tasks.create_task(show())


async def run_ride(args: argparse.Namespace) -> None:
    bridge = _bridge(args)
    async with _virtual_trainer(args, bridge.handle) as trainer:
        await _relay(bridge, trainer)


async def run_app(args: argparse.Namespace) -> None:
    bridge = _bridge(args)

    def change(values: dict) -> None:
        gear = PhysicalGear.parse(str(values.get("gear")))
        bridge.use_gear(gear)
        settings.save_gear(gear)

    async with (
        _virtual_trainer(args, bridge.handle) as trainer,
        Window(lambda: _window_state(bridge, trainer), change) as window,
    ):
        relay = asyncio.create_task(_relay(bridge, trainer))
        closed = asyncio.create_task(window.show())
        try:
            done, _ = await asyncio.wait({relay, closed}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            relay.cancel()
            closed.cancel()
            await asyncio.gather(relay, closed, return_exceptions=True)
        for task in done:
            task.result()  # raises what went wrong, if anything


def _window_state(bridge: Bridge, trainer: VirtualTrainer) -> dict:
    wanted, telemetry, weight = bridge.wanted, bridge.telemetry, bridge.app_weight
    erg = isinstance(wanted.load, SetPower)
    return {
        "name": trainer.identity.name,
        "rouvy": trainer.server.has_clients,
        "kickr": bridge.connected,
        "error": bridge.error,
        "power": telemetry and telemetry.power,
        "cadence": telemetry and round(telemetry.cadence),
        "ratio": wanted.ratio,
        "grade": None if erg else wanted.load.percent,
        "target": wanted.load.watts if erg else None,
        "chainring": wanted.gear.chainring,
        "cog": wanted.gear.cog,
        "weight": wanted.weight_kg,
        "fixed_weight": bridge.fixed_weight,
        "rider": weight and weight.rider,
        "bike": weight and weight.bike,
    }


async def _relay(bridge: Bridge, trainer: VirtualTrainer) -> None:
    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(bridge.run())
        tasks.create_task(_publish(trainer, lambda: bridge.telemetry or Telemetry()))


def _bridge(args: argparse.Namespace) -> Bridge:
    return Bridge(partial(Kickr, address=args.kickr), args.gear or settings.load_gear(), args.weight)


@asynccontextmanager
async def _virtual_trainer(
    args: argparse.Namespace, on_command: Callable[[Command], None]
) -> AsyncIterator[VirtualTrainer]:
    trainer = VirtualTrainer(
        on_command,
        address=args.address or local_ipv4_address(),
        port=args.port,
        name=args.name,
    )
    try:
        await trainer.start()
        LOG.info("In Rouvy, pair %r as the smart trainer. Ctrl+C stops.", trainer.identity.name)
        yield trainer
    finally:
        await trainer.close()


async def _publish(trainer: VirtualTrainer, telemetry: Callable[[], Telemetry]) -> None:
    while True:
        await trainer.publish(telemetry())
        await asyncio.sleep(PUBLISH_SECONDS)


def build_parser() -> argparse.ArgumentParser:
    network = argparse.ArgumentParser(add_help=False)
    network.add_argument("--address", help="IPv4 address of this computer to serve on")
    network.add_argument("--port", type=int, default=DEFAULT_PORT)
    network.add_argument(
        "--name", default=DEFAULT_NAME, help="name shown in Rouvy (default: %(default)s)"
    )

    trainer = argparse.ArgumentParser(add_help=False)
    trainer.add_argument(
        "--gear",
        type=PhysicalGear.parse,
        metavar="RINGxCOG",
        help="teeth the chain really sits on (default: as last set in the window)",
    )
    trainer.add_argument(
        "--weight",
        type=float,
        metavar="KG",
        help="rider plus bike (default: as set in Rouvy)",
    )
    trainer.add_argument("--kickr", metavar="ADDRESS", help="Bluetooth address, if you own several")

    parser = argparse.ArgumentParser(prog="virtual-gear-bridge", description=__doc__)
    parser.add_argument("-v", "--verbose", action="store_true", help="log every message")
    commands = parser.add_subparsers(required=True, metavar="command")

    app = commands.add_parser(
        "app", parents=[network, trainer], help="ride, with a window (the default)"
    )
    app.set_defaults(run=run_app)

    virtual = commands.add_parser(
        "virtual", parents=[network], help="step 1: Rouvy to virtual trainer, no KICKR"
    )
    virtual.set_defaults(run=run_virtual)

    kickr = commands.add_parser(
        "kickr", parents=[trainer], help="step 2: this app to KICKR, no Rouvy"
    )
    kickr.add_argument("--grade", type=float, default=0, help="grade to simulate, in percent")
    kickr.add_argument("--ratio", type=float, help="virtual gear ratio, for example 2.4")
    kickr.set_defaults(run=run_kickr)

    ride = commands.add_parser(
        "ride", parents=[network, trainer], help="step 3: Rouvy to KICKR, without a window"
    )
    ride.set_defaults(run=run_ride)
    return parser


def main() -> None:
    installed = sys.stderr is None  # the installed app has no terminal
    if installed:
        # The installer looks for this name, so it never replaces the app during a ride.
        ctypes.windll.kernel32.CreateMutexW(None, False, "VirtualGearBridge")
        sys.stdout = sys.stderr = LOG_FILE.open("a", encoding="utf-8", buffering=1)
    args = build_parser().parse_args(sys.argv[1:] or ["app"])
    logging.basicConfig(format="%(asctime)s %(levelname)-7s %(message)s", level=logging.INFO)
    if args.verbose:
        LOG.setLevel(logging.DEBUG)
    try:
        asyncio.run(args.run(args))
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError) as error:
        message = str(error)
        if isinstance(error, OSError) and error.errno == errno.EADDRINUSE:
            message = f"{APP_NAME} is already open, or another app uses its network port."
        if installed:
            LOG.error("%s", message)
            ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, 0x10)  # error icon
        raise SystemExit(f"error: {message}") from error
