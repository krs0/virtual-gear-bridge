import unittest

from virtual_gear_bridge import wahoo
from virtual_gear_bridge.gears import WHEEL_MM, PhysicalGear


class GearTests(unittest.TestCase):
    def test_wheel_scales_with_the_ratio_between_virtual_and_real_gear(self):
        gear = PhysicalGear.parse("42x14")
        self.assertEqual(gear.wheel_for(None), WHEEL_MM)
        self.assertAlmostEqual(gear.wheel_for(3.0), WHEEL_MM)
        self.assertAlmostEqual(gear.wheel_for(1.5), WHEEL_MM / 2)

    def test_wheel_always_fits_the_wahoo_field(self):
        wheel = PhysicalGear.parse("34x34").wheel_for(5.5)
        self.assertEqual(wahoo.wheel_circumference(wheel).hex(), "48e8fd")

    def test_rejects_nonsense(self):
        for text in ("42", "0x14", "ax14"):
            with self.subTest(text), self.assertRaises(ValueError):
                PhysicalGear.parse(text)


class WahooTests(unittest.TestCase):
    def test_commands(self):
        self.assertEqual(wahoo.erg(250).hex(), "42fa00")
        self.assertEqual(wahoo.simulation(83).hex(), "436c2004009001")
        self.assertEqual(wahoo.wheel_circumference(2070).hex(), "48dc50")
        self.assertEqual(wahoo.grade(-100).hex(), "460000")
        self.assertEqual(wahoo.grade(100).hex(), "46ffff")
