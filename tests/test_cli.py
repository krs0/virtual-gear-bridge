import asyncio
import contextlib
import io
import socket
import unittest
from unittest.mock import patch

from virtual_gear_bridge import cli
from virtual_gear_bridge.gears import PhysicalGear


class CliTests(unittest.TestCase):
    def test_every_step_parses(self):
        parser = cli.build_parser()
        self.assertIs(parser.parse_args(["virtual"]).run, cli.run_virtual)
        self.assertIs(parser.parse_args(["kickr", "--grade", "-3"]).run, cli.run_kickr)
        ride = parser.parse_args(["ride", "--gear", "34x17"])
        self.assertIs(ride.run, cli.run_ride)
        self.assertEqual(ride.gear, PhysicalGear(34, 17))
        self.assertIs(parser.parse_args(["app"]).run, cli.run_app)
        self.assertIsNone(ride.training_app)
        self.assertEqual(parser.parse_args(["app", "--for", "zwift"]).training_app, "zwift")

    def test_busy_port_is_a_plain_error(self):
        with socket.create_server(("127.0.0.1", 0)) as busy:
            port = str(busy.getsockname()[1])
            argv = ["virtual-gear-bridge", "ride", "--address", "127.0.0.1", "--port", port]
            with (
                patch("sys.argv", argv),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaisesRegex(SystemExit, "^error: .* already open"),
            ):
                cli.main()


class ShownAppsTests(unittest.IsolatedAsyncioTestCase):
    async def test_choosing_apps_from_the_installer(self):
        for last, chosen, hidden, now in (
            (None, ["rouvy"], ["zwift"], None),
            (None, ["zwift"], ["rouvy"], "zwift"),  # Rouvy is the default
            ("zwift", ["rouvy"], ["zwift"], "rouvy"),
            ("zwift", ["rouvy", "zwift"], [], None),
        ):
            with (
                self.subTest(last=last, chosen=chosen),
                patch.object(cli.settings, "load_app", return_value=last),
                patch.object(cli.settings, "save_app") as save_app,
                patch.object(cli.settings, "save_hidden_apps") as save_hidden,
            ):
                await cli.run_choose(cli.build_parser().parse_args(["choose", *chosen]))
                save_hidden.assert_called_once_with(hidden)
                saved = [call.args[0] for call in save_app.call_args_list]
                self.assertEqual(saved, [now] if now else [])

    async def test_turning_off_the_app_in_use_switches_to_the_other(self):
        test = self

        class FakeWindow:
            def __init__(self, page, state, change):
                self.state, self.change = state, change

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                pass

            async def show(self):
                test.assertEqual(self.state()["shown"], ["rouvy", "zwift"])
                for bad in ([], ["other"], "rouvy", None):
                    with test.assertRaises(ValueError):
                        await self.change({"shown": bad})
                await self.change({"shown": ["zwift"]})
                test.assertEqual(self.state()["app"], "zwift")
                test.assertEqual(self.state()["shown"], ["zwift"])
                await self.change({"shown": ["rouvy", "zwift"]})
                test.assertEqual(self.state()["app"], "zwift")
                test.assertEqual(self.state()["shown"], ["rouvy", "zwift"])

        async def relay(*_):
            await asyncio.Event().wait()

        async def advertise(*_):
            pass

        with socket.create_server(("127.0.0.1", 0)) as free:
            port = str(free.getsockname()[1])
        argv = ["app", "--for", "rouvy", "--address", "127.0.0.1", "--port", port]
        with (
            patch.object(cli, "Window", FakeWindow),
            patch.object(cli, "_relay", relay),
            patch("virtual_gear_bridge.dircon.DirconServer.advertise", advertise),
            patch.object(cli.settings, "load_hidden_apps", return_value=[]),
            patch.object(cli.settings, "save_app") as save_app,
            patch.object(cli.settings, "save_hidden_apps") as save_hidden,
        ):
            await cli.run_app(cli.build_parser().parse_args(argv))
        save_app.assert_called_once_with("zwift")
        self.assertEqual([call.args[0] for call in save_hidden.call_args_list], [["rouvy"], []])
