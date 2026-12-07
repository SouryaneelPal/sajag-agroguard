"""Live test for the NEO-6M GPS. Prints the position every second; Ctrl+C to stop.

Wiring: GPS VCC->pin 2 (5 V), GND->pin 6, GPS TX->pin 10 (GPIO15 RXD), GPS RX->pin 8 (GPIO14 TXD).
Run from the raspberry_pi/ folder with the venv active:
    python tests/test_gps_neo6m.py

Example output without a fix:
    No fix yet | satellites in view: 3 | in use: 0 | sentences: 120
If "sentences" stays at 0, the wiring or serial setup is wrong.
If sentences arrive but "satellites in view" stays at 0, the antenna cannot see
the sky: take it outdoors, ceramic side up, and wait (first fix can take 5-15 minutes).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sensors.common import SensorNotFoundError, load_config  # noqa: E402
from sensors.gps_neo6m import GPSNeo6M, format_status_line  # noqa: E402


def main() -> None:
    gps_config = load_config()["gps_neo6m"]
    try:
        gps_receiver = GPSNeo6M(gps_config["serial_port"], gps_config["baud_rate"],
                                gps_config["read_timeout_seconds"])
    except SensorNotFoundError as error:
        print(f"GPS not available: {error}")
        sys.exit(1)

    print(f"Listening on {gps_config['serial_port']}. Press Ctrl+C to stop.\n")
    try:
        while True:
            # update() itself waits about one second, so no extra sleep is needed.
            fix = gps_receiver.update(time_budget_seconds=1.0)
            # The wording lives in the driver so the unit tests can check it too.
            print(format_status_line(fix, gps_receiver.sentences_received))
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        gps_receiver.close()


if __name__ == "__main__":
    main()
