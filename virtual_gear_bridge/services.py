"""The Bluetooth services a virtual trainer can offer."""

from . import ftms, zwift
from .dircon import Characteristic, Property, Service

FITNESS_MACHINE = Service(
    ftms.FITNESS_MACHINE,
    (
        Characteristic(ftms.FEATURE, Property.READ, bytes.fromhex("835400000ce00000")),
        Characteristic(ftms.RESISTANCE_RANGE, Property.READ, bytes.fromhex("0a0096000a00")),
        Characteristic(ftms.CONTROL_POINT, Property.WRITE | Property.INDICATE),
        Characteristic(ftms.INDOOR_BIKE_DATA, Property.NOTIFY),
        Characteristic(ftms.TRAINING_STATUS, Property.READ, b"\x00\x01"),
    ),
)

CYCLING_POWER = Service(
    ftms.CYCLING_POWER,
    (
        Characteristic(ftms.POWER_FEATURE, Property.READ, bytes.fromhex("08000000")),
        Characteristic(ftms.SENSOR_LOCATION, Property.READ, b"\x0d"),
        Characteristic(ftms.POWER_MEASUREMENT, Property.NOTIFY),
    ),
)

ZWIFT = Service(
    zwift.SERVICE,
    (
        Characteristic(zwift.CONTROL, Property.WRITE),
        Characteristic(zwift.RIDING_DATA, Property.NOTIFY),
        Characteristic(zwift.RESPONSE, Property.INDICATE),
    ),
)
