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
