"""The whole app, as `virtual_gear_bridge app` runs it.

Only the outside is pretended: the KICKR, the training app and the browser window.
"""

import asyncio
import contextlib
import socket
import unittest
from unittest.mock import AsyncMock, patch

from virtual_gear_bridge import bridge, cli, settings, wahoo, window, zwift
from virtual_gear_bridge.apps import APPS
from virtual_gear_bridge.dircon import DirconServer
from virtual_gear_bridge.gears import PhysicalGear
from virtual_gear_bridge.model import Telemetry

from .pretend import TIMEOUT, PretendApp, PretendKickr, PretendWindow

LET_GO = ["48 dc 50", "46 00 80", "00", "01"]  # normal wheel, flat road, reset


class WholeAppTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.saved = {}
        self.kickr = PretendKickr()
        with socket.create_server(("127.0.0.1", 0)) as free:
            self.port = free.getsockname()[1]
        for change in (
            patch.object(settings, "_load", lambda _: dict(self.saved)),
            patch.object(settings, "_save", lambda _, **changes: self.saved.update(changes)),
            patch.object(DirconServer, "advertise", AsyncMock()),
            patch.object(bridge, "RETRY_SECONDS", 0.05),
            patch.object(window, "UPDATE_SECONDS", 0.01),
            self.kickr.plugged_in(),
        ):
            self.enterContext(change)

    @contextlib.asynccontextmanager
    async def app(self, *arguments):
        """Runs the app until the end of the block, and then closes its window."""
        shown = self.window = PretendWindow()

        async def show(real):
            await shown.show(real)

        address = "--address", "127.0.0.1", "--port", str(self.port)
        args = cli.build_parser().parse_args(["app", *address, *arguments])
        with patch.object(window.Window, "show", show):
            running = asyncio.create_task(cli.run_app(args))
            try:
                await asyncio.wait_for(shown.opened.wait(), TIMEOUT)
                yield
                shown.closed.set()
                await asyncio.wait_for(running, TIMEOUT)
            finally:
                running.cancel()
                await asyncio.gather(running, return_exceptions=True)

    async def training_app(self):
        app = PretendApp()
        await app.connect(self.port)
        self.addCleanup(app.leave)
        return app

    async def kickr_does(self, ready, what):
        try:
            async with asyncio.timeout(TIMEOUT):
                while not ready():
                    await asyncio.sleep(0.005)
        except TimeoutError:
            self.fail(f"the KICKR never got {what}, but {self.kickr.written}")

    async def kickr_feels(self, ratio, percent, gear="39x14"):
        """Waits until this gear and hill are what the KICKR was told last."""
        wheel = wahoo.wheel_circumference(PhysicalGear.parse(gear).wheel_for(ratio)).hex(" ")
        grade = wahoo.grade(percent).hex(" ")

        def ready():
            wheels = [command for command in self.kickr.written if command.startswith("48")]
            return wheels[-1:] == [wheel] and self.kickr.written[-1] == grade

        await self.kickr_does(ready, f"gear {ratio} ({wheel}) and hill {percent} ({grade})")

    async def kickr_is_free(self):
        await self.kickr_does(lambda: self.kickr.written[-4:] == LET_GO, "let go")

    async def test_a_ride_in_every_training_app(self):
        for key in APPS:
            with self.subTest(app=key):
                async with self.app("--for", key):
                    await self.window.until(app=key, kickr=True, app_connected=False, ratio=None)
                    rider = await self.training_app()
                    await self.window.until(app_connected=True)
                    await rider.subscribe(zwift.RIDING_DATA)

                    await rider.weigh(74, 8)
                    await rider.climb(5)
                    await rider.shift(2.04)
                    await self.kickr_feels(2.04, 5)
                    self.assertIn(wahoo.simulation(82).hex(" "), self.kickr.written)
                    await rider.climb(7)
                    await self.kickr_feels(2.04, 7)
                    await self.window.until(ratio=2.04, grade=7)

                    riding = Telemetry(power=200, cadence=90, speed=30)
                    self.kickr.report(riding)
                    await self.window.until(power=200, cadence=90)
                    await rider.reported(zwift.RIDING_DATA, zwift.encode_riding_data(riding))

                    rider.leave()
                    await self.kickr_is_free()
                    await self.window.until(app_connected=False, ratio=None, grade=0)
                    self.assertTrue(self.kickr.is_connected)
                self.assertFalse(self.kickr.is_connected)

    async def test_the_same_app_can_come_back(self):
        async with self.app():
            for ratio in (2.04, 1.67):
                await self.window.until(kickr=True, app_connected=False)
                rider = await self.training_app()
                await rider.shift(ratio)
                await self.kickr_feels(ratio, 0)
                rider.leave()
                await self.kickr_is_free()

    async def test_closing_the_window_during_a_ride_leaves_the_kickr_flat(self):
        async with self.app():
            await self.window.until(kickr=True)
            rider = await self.training_app()
            await rider.climb(9)
            await rider.shift(1.2)
            await self.kickr_feels(1.2, 9)
        self.assertEqual(self.kickr.written[-4:], LET_GO)
        self.assertFalse(self.kickr.is_connected)

    async def test_changing_the_training_app_keeps_the_kickr(self):
        async with self.app("--for", "rouvy"):
            await self.window.until(kickr=True)
            rouvy = await self.training_app()
            await rouvy.shift(2.04)
            await self.kickr_feels(2.04, 0)

            self.assertEqual(await self.window.change(app="zwift"), 204)
            with self.assertRaises(asyncio.IncompleteReadError):
                while True:
                    await rouvy.receive()
            await self.kickr_is_free()
            await self.window.until(app="zwift", kickr=True, app_connected=False)
            self.assertIn("Waiting for Zwift", await self.window.page())
            self.assertEqual(self.saved["app"], "zwift")

            await (await self.training_app()).shift(3.24)
            await self.kickr_feels(3.24, 0)
            self.assertEqual(self.kickr.connections, 1)
        async with self.app():  # and it is remembered
            await self.window.until(app="zwift")

    async def test_a_kickr_that_drops_out_gets_everything_again(self):
        async with self.app():
            await self.window.until(kickr=True)
            rider = await self.training_app()
            await rider.climb(4)
            await rider.shift(1.5)
            await self.kickr_feels(1.5, 4)
            self.kickr.report(Telemetry(power=200))
            await self.window.until(power=200)

            self.kickr.found = False
            self.kickr.written.clear()
            with self.assertLogs(bridge.LOG, "ERROR"):
                self.kickr.drop()
                state = await self.window.until(kickr=False, power=None)
                self.assertTrue(state["app_connected"])
                while "plugged in" not in (state["error"] or ""):
                    state = await self.window.until(kickr=False)
                self.kickr.found = True
                await self.window.until(kickr=True, error=None, ratio=1.5)
            await self.kickr_feels(1.5, 4)
            self.assertEqual(self.kickr.written[0], "20 ee fc")  # control is asked for again

    @contextlib.asynccontextmanager
    async def command(self, *arguments):
        """Runs one of the commands without a window."""
        args = cli.build_parser().parse_args(arguments)
        running = asyncio.create_task(args.run(args))
        try:
            yield
            self.assertFalse(running.done())
        finally:
            running.cancel()
            await asyncio.gather(running, return_exceptions=True)

    async def connect_soon(self):
        async with asyncio.timeout(TIMEOUT):
            while True:
                try:
                    return await self.training_app()
                except ConnectionRefusedError:
                    await asyncio.sleep(0.01)

    async def test_riding_without_a_window(self):
        network = "--address", "127.0.0.1", "--port", str(self.port)
        async with self.command("ride", *network, "--gear", "50x14", "--weight", "90"):
            rider = await self.connect_soon()
            await rider.weigh(70, 8)  # the given weight wins
            await rider.climb(3)
            await rider.shift(2.04)
            await self.kickr_feels(2.04, 3, "50x14")
            self.assertIn(wahoo.simulation(90).hex(" "), self.kickr.written)
            self.assertNotIn(wahoo.simulation(78).hex(" "), self.kickr.written)
        self.assertEqual(self.kickr.written[-4:], LET_GO)

    async def test_the_kickr_alone(self):
        async with self.command("kickr", "--ratio", "1.5", "--grade", "-2"):
            await self.kickr_feels(1.5, -2)
        self.assertEqual(self.kickr.written[-4:], LET_GO)

    async def test_the_training_app_alone(self):
        network = "--address", "127.0.0.1", "--port", str(self.port)
        with self.assertLogs(cli.LOG) as log:
            async with self.command("virtual", *network):
                rider = await self.connect_soon()
                await rider.subscribe(zwift.RIDING_DATA)
                await rider.shift(2.04)
                await rider.reported(zwift.RIDING_DATA, zwift.encode_riding_data(Telemetry()))
        self.assertIn("do not ride", log.output[0])
        self.assertTrue(any("ratio=2.04" in line for line in log.output))
        self.assertEqual(self.kickr.connections, 0)

    async def test_correcting_the_gear_of_the_bike(self):
        async with self.app():
            await self.window.until(kickr=True, chainring=39, cog=14)
            await (await self.training_app()).shift(2.04)
            await self.kickr_feels(2.04, 0)
            self.assertEqual(await self.window.change(gear="50x14"), 204)
            await self.kickr_feels(2.04, 0, "50x14")
            self.assertEqual(await self.window.change(gear="50x0"), 400)
            await self.window.until(chainring=50, cog=14, ratio=2.04)
        self.assertEqual(self.saved, {"gear": "50x14"})
        async with self.app():
            await self.window.until(chainring=50, cog=14)
