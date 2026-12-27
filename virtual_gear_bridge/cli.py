"""Virtual shifting for a Wahoo KICKR V5."""

import argparse
import asyncio
import ctypes
import errno
import logging
import sys
import tempfile
from collections.abc import Callable
from functools import partial
from pathlib import Path

from . import settings
from .apps import APPS, DEFAULT_APP, TrainingApp
from .bridge import Bridge
from .dircon import local_ipv4_address
from .gears import PhysicalGear
from .kickr import Kickr
from .model import Command, SetGearRatio, SetGrade, Telemetry
from .virtual_trainer import DEFAULT_PORT, TrainerHost, VirtualTrainer
from .window import Window, render_page

LOG = logging.getLogger("virtual_gear_bridge")
APP_NAME = "Virtual Gear Bridge"
LOG_FILE = Path(tempfile.gettempdir(), "virtual-gear-bridge.log")  # used without a terminal


async def run_virtual(args: argparse.Namespace) -> None:
    def show(command: Command) -> None:
        LOG.info("%s", command)

    LOG.warning("Connection test only: no KICKR is connected, so do not ride")
    async with _host(args, show) as host:
        await host.publish(Telemetry)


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
    async with _host(args, bridge.handle) as host:
        await _relay(bridge, host)


async def run_app(args: argparse.Namespace) -> None:
    bridge = _bridge(args)
    hidden = settings.load_hidden_apps()

    def shown() -> list[str]:
        return [key for key in APPS if key not in hidden or key == host.trainer.app.key]

    async def use(app: TrainingApp) -> None:
        if app is not host.trainer.app:
            await host.use(app)
            settings.save_app(app.key)

    async def change(values: dict) -> None:
        nonlocal hidden
        if "shown" in values:
            wanted = values["shown"]
            if not isinstance(wanted, list) or not any(key in wanted for key in APPS):
                raise ValueError("at least one training app has to stay on")
            if host.trainer.app.key not in wanted:
                await use(next(app for key, app in APPS.items() if key in wanted))
            hidden = [key for key in APPS if key not in wanted]
            settings.save_hidden_apps(hidden)
        if "app" in values:
            app = APPS.get(str(values["app"]))
            if app is None:
                raise ValueError("unknown training app")
            await use(app)
        if "gear" in values:
            gear = PhysicalGear.parse(str(values["gear"]))
            bridge.use_gear(gear)
            settings.save_gear(gear)

    async with (
        _host(args, bridge.handle) as host,
        Window(
            lambda: render_page(host.trainer.app, APPS.values(), shown()),
            lambda: _window_state(bridge, host.trainer) | {"shown": shown()},
            change,
        ) as window,
    ):
        relay = asyncio.create_task(_relay(bridge, host))
        closed = asyncio.create_task(window.show())
        try:
            done, _ = await asyncio.wait({relay, closed}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            relay.cancel()
            closed.cancel()
            await asyncio.gather(relay, closed, return_exceptions=True)
        for task in done:
            task.result()  # raises what went wrong, if anything


async def run_choose(args: argparse.Namespace) -> None:
    hidden = [key for key in APPS if key not in args.apps]
    settings.save_hidden_apps(hidden)
    if (settings.load_app() or DEFAULT_APP.key) in hidden:
        settings.save_app(args.apps[0])


def _window_state(bridge: Bridge, trainer: VirtualTrainer) -> dict:
    wanted, telemetry = bridge.wanted, bridge.telemetry
    return {
        "name": trainer.identity.name,
        "app": trainer.app.key,
        "app_connected": trainer.server.has_clients,
        "kickr": bridge.connected,
        "error": bridge.error,
        "power": telemetry and telemetry.power,
        "cadence": telemetry and round(telemetry.cadence),
        "ratio": wanted.ratio,
        "grade": wanted.grade.percent,
        "chainring": wanted.gear.chainring,
        "cog": wanted.gear.cog,
    }


async def _relay(bridge: Bridge, host: TrainerHost) -> None:
    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(bridge.run())
        tasks.create_task(host.publish(lambda: bridge.telemetry or Telemetry()))


def _bridge(args: argparse.Namespace) -> Bridge:
    return Bridge(partial(Kickr, address=args.kickr), args.gear or settings.load_gear(), args.weight)


def _host(args: argparse.Namespace, on_command: Callable[[Command], None]) -> TrainerHost:
    address = args.address or local_ipv4_address()

    def create(app: TrainingApp) -> VirtualTrainer:
        return VirtualTrainer(app, on_command, address=address, port=args.port, name=args.name)

    key = args.training_app or str(settings.load_app())
    return TrainerHost(create, APPS.get(key, DEFAULT_APP))


def build_parser() -> argparse.ArgumentParser:
    network = argparse.ArgumentParser(add_help=False)
    network.add_argument(
        "--for",
        dest="training_app",
        choices=APPS,
        help="the training app you ride in (default: as last chosen in the window)",
    )
    network.add_argument("--address", help="IPv4 address of this computer to serve on")
    network.add_argument("--port", type=int, default=DEFAULT_PORT)
    network.add_argument("--name", help="trainer name shown in the training app")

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
        help="rider plus bike (default: as set in the training app)",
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
        "virtual", parents=[network], help="step 1: training app to virtual trainer, no KICKR"
    )
    virtual.set_defaults(run=run_virtual)

    kickr = commands.add_parser(
        "kickr", parents=[trainer], help="step 2: this app to KICKR, no training app"
    )
    kickr.add_argument("--grade", type=float, default=0, help="grade to simulate, in percent")
    kickr.add_argument("--ratio", type=float, help="virtual gear ratio, for example 2.4")
    kickr.set_defaults(run=run_kickr)

    ride = commands.add_parser(
        "ride", parents=[network, trainer], help="step 3: training app to KICKR, without a window"
    )
    ride.set_defaults(run=run_ride)

    choose = commands.add_parser(
        "choose", help="set which training apps the window shows (the installer uses this)"
    )
    choose.add_argument("apps", nargs="+", choices=APPS)
    choose.set_defaults(run=run_choose)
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
