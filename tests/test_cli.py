import contextlib
import io
import socket
import tempfile
import unittest
from pathlib import Path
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

    def test_the_installed_app_shows_errors_in_a_box(self):
        async def fail(_):
            raise RuntimeError("No local network found")

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(cli, "LOG_FILE", Path(folder, "app.log")),
            patch.object(cli, "run_app", fail),
            patch.object(cli.ctypes, "windll") as windows,
            patch.object(cli.logging, "basicConfig"),
            patch("sys.argv", ["virtual-gear-bridge"]),
            patch("sys.stdout"),
            patch("sys.stderr", None),
            self.assertRaises(SystemExit),
            self.assertLogs(cli.LOG, "ERROR"),
        ):
            try:
                cli.main()
            finally:
                cli.sys.stderr.close()  # the log file
        self.assertIn("No local network found", windows.user32.MessageBoxW.call_args.args)
        windows.kernel32.CreateMutexW.assert_called_once()  # the installer looks for it


class ChooseTests(unittest.IsolatedAsyncioTestCase):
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
