"""HC-SR04 driver logic with a stand-in for gpiozero's DistanceSensor."""

from types import SimpleNamespace

import pytest

from sensors.ultrasonic_hcsr04 import UltrasonicHCSR04


def make_ultrasonic(distance_in_metres: float, maximum_distance_metres: float = 4.0) -> UltrasonicHCSR04:
    # Skip __init__ (which needs real GPIO pins) and plug in a fake distance reading.
    ultrasonic_sensor = UltrasonicHCSR04.__new__(UltrasonicHCSR04)
    ultrasonic_sensor.maximum_distance_metres = maximum_distance_metres
    ultrasonic_sensor.distance_sensor = SimpleNamespace(distance=distance_in_metres)
    return ultrasonic_sensor


@pytest.mark.parametrize(("distance_in_metres", "expected_centimetres"), [(0.25, 25.0), (1.2346, 123.5), (0.0, 0.0)])
def test_distance_is_converted_to_centimetres(distance_in_metres: float, expected_centimetres: float) -> None:
    assert make_ultrasonic(distance_in_metres).read_distance_in_centimetres() == expected_centimetres


def test_no_echo_is_reported_as_none_not_as_maximum_range() -> None:
    # gpiozero reports exactly max_distance when no echo returns.
    assert make_ultrasonic(4.0).read_distance_in_centimetres() is None
