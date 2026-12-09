"""HC-SR04 ultrasonic distance sensor driver (uses the gpiozero library).

Wiring (HC-SR04 -> Raspberry Pi 4, physical pin numbers):
    VCC  -> pin 4 (5 V)      the HC-SR04 needs 5 V to work (pin 2 is used by the GPS)
    GND  -> pin 14 (GND)
    Trig -> pin 16 (GPIO23)  a 3.3 V trigger pulse is enough for the sensor
    Echo -> voltage divider -> pin 18 (GPIO24)

    !! The Echo pin outputs 5 V, which would damage the Pi's 3.3 V GPIO. !!
    Echo ---[ 1 kOhm ]---+---> GPIO24 (pin 18)
                         |
                     [ 2.2 kOhm ]
                         |
                        GND
    1 kOhm + 2.2 kOhm divider: 5 V x 2.2k / (1k + 2.2k) = about 3.4 V at the GPIO pin.

How it works: the Pi sends a 10 microsecond pulse on Trig; the sensor sends an
ultrasonic burst and holds Echo HIGH until the echo returns. The HIGH time
multiplied by the speed of sound, divided by 2 (there and back), is the distance.
gpiozero does this timing for us.
"""

from __future__ import annotations

import warnings

from sensors.common import SensorNotFoundError

try:
    from gpiozero import DistanceSensor
    from gpiozero.exc import GPIOZeroError
except ImportError:
    DistanceSensor = None
    GPIOZeroError = Exception


class UltrasonicHCSR04:
    def __init__(self, trigger_gpio: int = 23, echo_gpio: int = 24,
                 maximum_distance_metres: float = 4.0) -> None:
        if DistanceSensor is None:
            raise SensorNotFoundError("gpiozero is not installed. Run setup_pi.sh and activate the venv.")
        self.maximum_distance_metres = maximum_distance_metres
        try:
            self.distance_sensor = DistanceSensor(
                echo=echo_gpio,
                trigger=trigger_gpio,
                max_distance=maximum_distance_metres,
            )
        except GPIOZeroError as gpio_error:
            raise SensorNotFoundError(
                f"Could not set up HC-SR04 on Trig GPIO{trigger_gpio} / Echo GPIO{echo_gpio}: {gpio_error}. "
                "Are you running this on the Raspberry Pi?"
            ) from gpio_error

    def read_distance_in_centimetres(self) -> float | None:
        """Return the distance in cm, or None if nothing was detected within range.

        gpiozero reports exactly max_distance when no echo came back, so we turn
        that into None rather than pretending an object is at the maximum range.
        """
        with warnings.catch_warnings():
            # gpiozero warns "no echo received" on every miss; we handle it via None instead.
            warnings.simplefilter("ignore")
            distance_in_metres = self.distance_sensor.distance
        if distance_in_metres >= self.maximum_distance_metres:
            return None
        return round(distance_in_metres * 100.0, 1)

    def close(self) -> None:
        self.distance_sensor.close()
