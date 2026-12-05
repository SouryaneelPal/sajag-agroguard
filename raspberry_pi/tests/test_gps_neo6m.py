"""Live test for the NEO-6M GPS. Prints the position every second; Ctrl+C to stop.

Wiring: GPS VCC->pin 2 (5 V), GND->pin 6, GPS TX->pin 10 (GPIO15 RXD), GPS RX->pin 8 (GPIO14 TXD).
Run from the raspberry_pi/ folder with the venv active:
    python tests/test_gps_neo6m.py

If "sentences received" stays at 0, the wiring or serial setup is wrong.
If sentences arrive but there is no fix, take the antenna outdoors and wait.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sensors.common import SensorNotFoundError, load_config  # noqa: E402
from sensors.gps_neo6m import GPSNeo6M  # noqa: E402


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
            if fix.has_fix:
                print(
                    f"FIX  lat={fix.latitude_in_degrees:.6f}  lon={fix.longitude_in_degrees:.6f}  "
                    f"alt={fix.altitude_in_metres} m  satellites={fix.number_of_satellites}  "
                    f"speed={fix.speed_in_kilometres_per_hour} km/h  UTC={fix.utc_time_text}"
                )
            else:
                print(
                    f"No fix yet (satellites in use: {fix.number_of_satellites}, "
                    f"sentences received: {gps_receiver.sentences_received})"
                )
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        gps_receiver.close()


if __name__ == "__main__":
    main()
