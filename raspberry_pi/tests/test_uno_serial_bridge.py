"""Live test for the Arduino Uno water-sensor bridge. Prints each message; Ctrl+C to stop.

Before running: upload arduino_uno/water_sensor_bridge/water_sensor_bridge.ino to the Uno,
then connect the Uno to the Pi by USB.
Run from the raspberry_pi/ folder with the venv active:
    python tests/test_uno_serial_bridge.py

Check: touch the sensor traces with a wet finger or drip water on them; raw_value should rise.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sensors.common import SensorNotFoundError, load_config  # noqa: E402
from sensors.uno_serial_bridge import UnoSerialBridge  # noqa: E402


def main() -> None:
    uno_config = load_config()["uno_serial_bridge"]
    try:
        uno_bridge = UnoSerialBridge(uno_config["serial_port"], uno_config["baud_rate"],
                                     uno_config["read_timeout_seconds"])
    except SensorNotFoundError as error:
        print(f"Arduino Uno not available: {error}")
        sys.exit(1)

    print(f"Listening on {uno_config['serial_port']}. Press Ctrl+C to stop.\n")
    try:
        while True:
            # readline() blocks for up to the timeout; the Uno sends once per second.
            message = uno_bridge.read_one_message()
            if message is None:
                print(f"(no valid message; bad lines skipped so far: {uno_bridge.bad_lines_skipped})")
            elif message.get("sensor") == "water":
                print(f"Water sensor raw={message.get('raw_value')}  voltage={message.get('voltage')} V")
            else:
                print(f"Uno says: {message}")
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        uno_bridge.close()


if __name__ == "__main__":
    main()
