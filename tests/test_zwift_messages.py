import unittest

from virtual_gear_bridge import zwift
from virtual_gear_bridge.model import SetGearRatio, SetGrade, SetWeight, Telemetry


class ZwiftSessionTests(unittest.TestCase):
    def setUp(self):
        self.session = zwift.ZwiftSession("54321")

    def test_handshake(self):
        commands, replies = self.session.handle(b"RideOn\x02\x00")
        self.assertEqual(commands, [])
        self.assertEqual(replies, [(zwift.RESPONSE, b"RideOn\x02\x00")])

    def test_gear_ratio_is_decoded_and_confirmed(self):
        commands, replies = self.session.handle(bytes.fromhex("042a0410c0bb01"))
        self.assertEqual(commands, [SetGearRatio(2.4)])
        confirmation = bytes.fromhex("3c0888041206 0a0440c0bb01")
        self.assertEqual(replies, [(zwift.RESPONSE, confirmation)])
        # and the same answer when the app asks for the current gear
        _, replies = self.session.handle(bytes.fromhex("00088804"))
        self.assertEqual(replies, [(zwift.RESPONSE, confirmation)])

    def test_two_byte_gear_ratio(self):
        commands, replies = self.session.handle(bytes.fromhex("042a0310cc3a"))
        self.assertEqual(commands, [SetGearRatio(0.75)])
        self.assertEqual(replies[0][1], bytes.fromhex("3c08880412050a0340cc3a"))

    def test_gear_ratio_sent_together_with_weights(self):
        commands, _ = self.session.handle(bytes.fromhex("042a0a10c0bb0120e80728e03a"))
        self.assertEqual(commands, [SetGearRatio(2.4), SetWeight(rider=75.2, bike=10)])

    def test_zero_ratio_turns_shifting_off(self):
        commands, _ = self.session.handle(bytes.fromhex("042a021000"))
        self.assertEqual(commands, [SetGearRatio(None)])

    def test_grade_after_a_leading_wind_field(self):
        # inner fields: wind = 0, grade = zigzag(-250)
        commands, _ = self.session.handle(bytes.fromhex("0422050800 10f303"))
        self.assertEqual(commands, [SetGrade(-2.5)])

    def test_target_power_is_left_out(self):
        commands, _ = self.session.handle(bytes.fromhex("0418fa01"))
        self.assertEqual(commands, [])

    def test_fields_of_other_kinds_are_skipped(self):
        fixed = "09" + "00" * 8 + "15" + "00" * 4  # field 1 with 8 bytes, field 2 with 4
        commands, _ = self.session.handle(bytes.fromhex("04" + fixed + "2a0410c0bb01"))
        self.assertEqual(commands, [SetGearRatio(2.4)])

    def test_weights(self):
        commands, _ = self.session.handle(bytes.fromhex("042a0620ee0528e839"))
        self.assertEqual(commands, [SetWeight(rider=74, bike=7.5)])

    def test_device_info_is_a_well_formed_message(self):
        _, [(characteristic, reply)] = self.session.handle(bytes.fromhex("000800"))
        self.assertEqual(characteristic, zwift.RESPONSE)
        self.assertEqual(reply[:5], bytes.fromhex("3c08001232"))
        device = zwift.decode_fields(zwift.decode_fields(zwift.decode_fields(reply[1:])[2])[1])
        self.assertEqual(device[6], b"54321".ljust(15, b"\0"))

    def test_setting_the_log_level_needs_no_answer(self):
        self.assertEqual(self.session.handle(bytes.fromhex("410802")), ([], []))

    def test_unknown_info_page_gets_an_empty_answer(self):
        commands, replies = self.session.handle(bytes.fromhex("00088004"))
        self.assertEqual(commands, [])
        self.assertEqual(replies, [(zwift.RESPONSE, bytes.fromhex("3c0880041200"))])

    def test_unknown_and_malformed_messages(self):
        self.assertEqual(self.session.handle(b"\x99\x01"), (None, []))
        for malformed in ("042a0a10", "04ff", "0420", "042801"):
            with self.subTest(malformed), self.assertRaises(ValueError):
                self.session.handle(bytes.fromhex(malformed))

    def test_riding_data(self):
        data = zwift.encode_riding_data(Telemetry(power=300, cadence=90, speed=30))
        self.assertEqual(data[0], 3)
        fields = zwift.decode_fields(data[1:])
        self.assertEqual((fields[1], fields[2], fields[3]), (300, 90, 3000))
