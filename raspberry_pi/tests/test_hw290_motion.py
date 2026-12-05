"""Live test for the HW-290 / GY-87 module. Prints readings every second; Ctrl+C to stop.

Wiring: VCC->pin 1 (3.3 V), GND->pin 6, SDA->pin 3 (GPIO2), SCL->pin 5 (GPIO3).
Run from the raspberry_pi/ folder with the venv active:
    python tests/test_hw290_motion.py

Things to try: tilt the board (acceleration changes; flat on a table Z is about 1 g),
rotate it (gyro and heading change), lift it a metre (altitude changes slightly).
"""

import sys
import time
from pathlib import Path

# Let this script import the sensors package from the folder above.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sensors.common import SensorNotFoundError, load_config  # noqa: E402
from sensors.hw290_motion import HW290Module  # noqa: E402


def main() -> None:
    config = load_config()
    try:
        hw290_board = HW290Module(config["hw290_motion"], config["i2c"]["bus_number"])
    except SensorNotFoundError as error:
        print(f"HW-290 not available: {error}")
        sys.exit(1)

    for problem in hw290_board.problems:
        print(f"WARNING: {problem}")

    print("Reading HW-290 every second. Press Ctrl+C to stop.\n")
    try:
        while True:
            if hw290_board.motion_sensor is not None:
                motion = hw290_board.motion_sensor.read()
                print(
                    f"Accel (g)  X={motion.acceleration_x_in_g:+.2f} "
                    f"Y={motion.acceleration_y_in_g:+.2f} Z={motion.acceleration_z_in_g:+.2f} | "
                    f"Gyro (deg/s) X={motion.rotation_x_in_degrees_per_second:+7.2f} "
                    f"Y={motion.rotation_y_in_degrees_per_second:+7.2f} "
                    f"Z={motion.rotation_z_in_degrees_per_second:+7.2f} | "
                    f"Chip {motion.chip_temperature_in_celsius:.1f} C"
                )
            if hw290_board.pressure_sensor is not None:
                pressure = hw290_board.pressure_sensor.read()
                print(
                    f"Air {pressure.air_temperature_in_celsius:.1f} C | "
                    f"Pressure {pressure.pressure_in_hectopascals:.2f} hPa | "
                    f"Altitude (estimate) {pressure.estimated_altitude_in_metres:.1f} m"
                )
            if hw290_board.compass_sensor is not None:
                try:
                    compass = hw290_board.compass_sensor.read()
                    print(f"Heading {compass.heading_in_degrees:.1f} deg (hold the board flat)")
                except ValueError as overflow_error:
                    print(f"Compass: {overflow_error}")
            print("-" * 60)
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        hw290_board.close()


if __name__ == "__main__":
    main()
