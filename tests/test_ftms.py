import struct
import unittest

from virtual_gear_bridge import ftms
from virtual_gear_bridge.model import SetGrade, Telemetry


class ControlPointTests(unittest.TestCase):
    def test_simulation_carries_a_signed_grade(self):
        command, reply = ftms.handle_control_point(bytes.fromhex("11 0000 06ff 28 33"))
        self.assertEqual(command, SetGrade(-2.5))
        self.assertEqual(reply, b"\x80\x11\x01")

    def test_target_power_is_refused(self):
        self.assertEqual(
            ftms.handle_control_point(bytes.fromhex("05 fa00")), (None, b"\x80\x05\x02")
        )

    def test_unsupported_and_truncated_commands_are_not_reported_as_success(self):
        self.assertEqual(ftms.handle_control_point(b"\x04\x10"), (None, b"\x80\x04\x02"))
        self.assertEqual(ftms.handle_control_point(b"\x11\x00"), (None, b"\x80\x11\x03"))


class TelemetryTests(unittest.TestCase):
    def test_indoor_bike_data_round_trip(self):
        telemetry = Telemetry(power=210, cadence=87.5, speed=31.25)
        data = ftms.encode_indoor_bike_data(telemetry)
        self.assertEqual(ftms.update_from_indoor_bike_data(Telemetry(), data), telemetry)

    def test_skips_optional_fields_and_keeps_missing_ones(self):
        # no speed; average speed, distance, resistance and power present
        flags = 1 | 1 << 1 | 1 << 4 | 1 << 5 | 1 << 6
        data = struct.pack("<HH3shh", flags, 9999, b"\1\2\3", 7, 180)
        updated = ftms.update_from_indoor_bike_data(Telemetry(cadence=80, speed=30), data)
        self.assertEqual(updated, Telemetry(power=180, cadence=80, speed=30))

    def test_truncated_data_is_rejected(self):
        with self.assertRaises(ValueError):
            ftms.update_from_indoor_bike_data(Telemetry(), b"\x44\x00\x01")

    def test_crank_data_encodes_cadence(self):
        now = 0.0
        encoder = ftms.PowerMeasurementEncoder(lambda: now)
        samples = []
        for _ in range(80):
            now += 0.25
            _, power, turns, at = struct.unpack("<HhHH", encoder.encode(Telemetry(200, 90)))
            self.assertEqual(power, 200)
            samples.append((turns, at))
        (turns_a, at_a), (turns_b, at_b) = samples[10], samples[-1]
        self.assertAlmostEqual((turns_b - turns_a) / ((at_b - at_a) / 1024) * 60, 90, delta=0.5)
