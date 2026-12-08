"""Live test for the HC-SR04 ultrasonic sensor. Prints distance every second; Ctrl+C to stop.

Wiring: VCC->pin 4 (5 V), GND->pin 14, Trig->pin 16 (GPIO23),
        Echo->1 kOhm + 2.2 kOhm voltage divider (about 3.4 V at the GPIO)->pin 18 (GPIO24).
        NEVER connect Echo directly.
Run from the raspberry_pi/ folder with the venv active:
    python tests/test_ultrasonic_hcsr04.py

Check: hold a book at a measured distance (e.g. 30 cm with a ruler) and compare.
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sensors.common import SensorNotFoundError, load_config  # noqa: E402
from sensors.ultrasonic_hcsr04 import UltrasonicHCSR04  # noqa: E402


def main() -> None:
    ultrasonic_config = load_config()["ultrasonic_hcsr04"]
    try:
        ultrasonic_sensor = UltrasonicHCSR04(
            ultrasonic_config["trigger_gpio"],
            ultrasonic_config["echo_gpio"],
            ultrasonic_config["maximum_distance_metres"],
        )
    except SensorNotFoundError as error:
        print(f"HC-SR04 not available: {error}")
        sys.exit(1)

    print("Measuring distance every second. Press Ctrl+C to stop.\n")
    try:
        while True:
            distance_in_centimetres = ultrasonic_sensor.read_distance_in_centimetres()
            if distance_in_centimetres is None:
                print("No echo (nothing in range, or check the Echo divider wiring)")
            else:
                print(f"Distance: {distance_in_centimetres:.1f} cm")
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        ultrasonic_sensor.close()


if __name__ == "__main__":
    main()
