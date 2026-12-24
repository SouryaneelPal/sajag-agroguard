"""Sajag AgroGuard data logger.

Reads every connected sensor every N seconds (log_interval_seconds in config.yaml)
and appends one row per reading to a CSV file in logs/, together with a timestamp
and the GPS position. Sensors that are not connected are skipped with a message
instead of crashing the program, and an empty cell is written for them.

Each reading is ALSO saved in the backend's SQLite database (table sensor_readings),
so the web app can show it at GET /api/readings/latest. The database file is the same
one the web app uses: SAJAG_DB_PATH if set, otherwise raspberry_pi/data/sajag.db.
Only sensors that really gave values that cycle get a database row, marked simulated = 0.

When SAJAG_VALVE=uno is set, the backend (app/main.py) owns the Uno's serial port to run
the valve, and saves the Uno's water readings itself. The logger then skips the Uno, so
two programs never open the same port. Set SAJAG_VALVE the same way for both programs.

Sensors used (see docs/wiring.md for full wiring):
    HW-290 (MPU-6050, BMP180, HMC5883L) on I2C bus 1
    ADS1115 analogue-to-digital converter (A0-A3 in volts) on the same I2C bus, address 0x48
    NEO-6M GPS on /dev/serial0
    HC-SR04 ultrasonic on GPIO23 (Trig) / GPIO24 (Echo, through divider)
    Arduino Uno water sensor on /dev/serial/by-id/usb-1a86_USB2.0-Ser_-if00-port0 (CH340 clone)

Run from the raspberry_pi/ folder with the venv active:
    python data_logger.py                 # uses the interval from config.yaml
    python data_logger.py --interval 10   # override the interval
    python data_logger.py --once          # take a single reading and exit
    python data_logger.py --no-database   # CSV only, skip the SQLite database
Stop with Ctrl+C. Each run creates a new file, e.g. logs/agroguard_20261205_164500.csv
"""

from __future__ import annotations

import argparse
import csv
import os
import time
from datetime import datetime
from pathlib import Path

from app import db as sajag_database
from sensors.ads1115_adc import ADS1115Board
from sensors.common import RASPBERRY_PI_FOLDER, SensorNotFoundError, load_config
from sensors.gps_neo6m import GPSNeo6M
from sensors.hw290_motion import HW290Module
from sensors.ultrasonic_hcsr04 import UltrasonicHCSR04
from sensors.uno_serial_bridge import UnoSerialBridge

# A fixed column list means every CSV has the same layout, even when some
# sensors are missing - the cells for missing sensors are simply left empty.
CSV_COLUMNS = [
    "timestamp_local",
    "gps_has_fix",
    "latitude_degrees",
    "longitude_degrees",
    "gps_altitude_metres",
    "gps_satellites_in_use",
    "gps_satellites_in_view",
    "gps_hdop",
    "acceleration_x_g",
    "acceleration_y_g",
    "acceleration_z_g",
    "rotation_x_degrees_per_second",
    "rotation_y_degrees_per_second",
    "rotation_z_degrees_per_second",
    "mpu6050_chip_temperature_celsius",
    "bmp180_air_temperature_celsius",
    "bmp180_pressure_hectopascals",
    "compass_heading_degrees",
    "ultrasonic_distance_centimetres",
    "water_sensor_raw_value",
    "water_sensor_voltage",
    # Raw ADC volts for testing: nothing is wired to A0-A3 yet (the MiCS-6814 has not arrived).
    "ads1115_a0_volts",
    "ads1115_a1_volts",
    "ads1115_a2_volts",
    "ads1115_a3_volts",
]


# Which CSV columns belong to which sensor in the database. The keys inside each group are
# the names used in sensor_readings.values_json and in GET /api/readings/latest.
DATABASE_SENSOR_FIELDS = {
    "gps": {
        "has_fix": "gps_has_fix",
        "latitude_degrees": "latitude_degrees",
        "longitude_degrees": "longitude_degrees",
        "altitude_metres": "gps_altitude_metres",
        "satellites_in_use": "gps_satellites_in_use",
        "satellites_in_view": "gps_satellites_in_view",
        "hdop": "gps_hdop",
    },
    "mpu6050": {
        "acceleration_x_g": "acceleration_x_g",
        "acceleration_y_g": "acceleration_y_g",
        "acceleration_z_g": "acceleration_z_g",
        "rotation_x_degrees_per_second": "rotation_x_degrees_per_second",
        "rotation_y_degrees_per_second": "rotation_y_degrees_per_second",
        "rotation_z_degrees_per_second": "rotation_z_degrees_per_second",
        "chip_temperature_celsius": "mpu6050_chip_temperature_celsius",
    },
    "bmp180": {
        "air_temperature_celsius": "bmp180_air_temperature_celsius",
        "pressure_hectopascals": "bmp180_pressure_hectopascals",
    },
    "hmc5883l": {"heading_degrees": "compass_heading_degrees"},
    "hcsr04": {"distance_centimetres": "ultrasonic_distance_centimetres"},
    "water_sensor": {"raw_value": "water_sensor_raw_value", "voltage": "water_sensor_voltage"},
    "ads1115": {"a0_volts": "ads1115_a0_volts", "a1_volts": "ads1115_a1_volts",
                "a2_volts": "ads1115_a2_volts", "a3_volts": "ads1115_a3_volts"},
}


def backend_owns_the_uno() -> bool:
    """True when SAJAG_VALVE=uno: the backend drives the valve through the Uno's port."""
    return os.getenv("SAJAG_VALVE", "").strip().lower() == "uno"


def connect_sensors(config: dict) -> dict:
    """Try to connect every sensor we own. Returns only the ones that answered."""
    connected_sensors: dict = {}

    print("Checking sensors...")
    try:
        hw290_board = HW290Module(config["hw290_motion"], config["i2c"]["bus_number"])
        connected_sensors["hw290"] = hw290_board
        for problem in hw290_board.problems:
            print(f"  [partial] HW-290: {problem}")
        print("  [ok]      HW-290")
    except SensorNotFoundError as error:
        print(f"  [skip]    HW-290: {error}")

    try:
        connected_sensors["ads1115"] = ADS1115Board(config["ads1115_adc"], config["i2c"]["bus_number"])
        print("  [ok]      ADS1115 (A0-A3 in volts)")
    except SensorNotFoundError as error:
        print(f"  [skip]    ADS1115: {error}")

    gps_config = config["gps_neo6m"]
    try:
        connected_sensors["gps"] = GPSNeo6M(
            gps_config["serial_port"], gps_config["baud_rate"], gps_config["read_timeout_seconds"]
        )
        print("  [ok]      GPS serial port opened (a position fix may take minutes outdoors)")
    except SensorNotFoundError as error:
        print(f"  [skip]    GPS: {error}")

    ultrasonic_config = config["ultrasonic_hcsr04"]
    try:
        connected_sensors["ultrasonic"] = UltrasonicHCSR04(
            ultrasonic_config["trigger_gpio"],
            ultrasonic_config["echo_gpio"],
            ultrasonic_config["maximum_distance_metres"],
        )
        print("  [ok]      HC-SR04 pins set up")
    except SensorNotFoundError as error:
        print(f"  [skip]    HC-SR04: {error}")

    uno_config = config["uno_serial_bridge"]
    if backend_owns_the_uno():
        print("  [skip]    Arduino Uno: SAJAG_VALVE=uno, so the backend owns its serial port and saves its "
              "water readings itself (two programs must never open the same port)")
    else:
        try:
            connected_sensors["uno"] = UnoSerialBridge(
                uno_config["serial_port"], uno_config["baud_rate"], uno_config["read_timeout_seconds"]
            )
            print("  [ok]      Arduino Uno")
        except SensorNotFoundError as error:
            print(f"  [skip]    Arduino Uno: {error}")

    return connected_sensors


def rounded_or_blank(value: float | None, decimal_places: int) -> float | str:
    """Round a number for the CSV, or return an empty cell if there is no value."""
    return "" if value is None else round(value, decimal_places)


def take_one_reading(connected_sensors: dict) -> dict:
    """Read every connected sensor once. A sensor that fails this time leaves blank cells."""
    row: dict = {column_name: "" for column_name in CSV_COLUMNS}
    row["timestamp_local"] = datetime.now().astimezone().isoformat(timespec="seconds")

    gps_receiver = connected_sensors.get("gps")
    if gps_receiver is not None:
        try:
            fix = gps_receiver.update(time_budget_seconds=1.2)
            row["gps_has_fix"] = fix.has_fix
            row["gps_satellites_in_use"] = "" if fix.satellites_in_use is None else fix.satellites_in_use
            row["gps_satellites_in_view"] = "" if fix.satellites_in_view is None else fix.satellites_in_view
            row["gps_hdop"] = rounded_or_blank(fix.horizontal_dilution_of_precision, 2)
            # Only write a position when there is a real fix - never an old or guessed one.
            if fix.has_fix:
                row["latitude_degrees"] = fix.latitude_in_degrees
                row["longitude_degrees"] = fix.longitude_in_degrees
                row["gps_altitude_metres"] = "" if fix.altitude_in_metres is None else fix.altitude_in_metres
        except OSError as error:
            print(f"GPS read failed this cycle: {error}")

    hw290_board = connected_sensors.get("hw290")
    if hw290_board is not None:
        try:
            if hw290_board.motion_sensor is not None:
                motion = hw290_board.motion_sensor.read()
                row["acceleration_x_g"] = rounded_or_blank(motion.acceleration_x_in_g, 3)
                row["acceleration_y_g"] = rounded_or_blank(motion.acceleration_y_in_g, 3)
                row["acceleration_z_g"] = rounded_or_blank(motion.acceleration_z_in_g, 3)
                row["rotation_x_degrees_per_second"] = rounded_or_blank(motion.rotation_x_in_degrees_per_second, 2)
                row["rotation_y_degrees_per_second"] = rounded_or_blank(motion.rotation_y_in_degrees_per_second, 2)
                row["rotation_z_degrees_per_second"] = rounded_or_blank(motion.rotation_z_in_degrees_per_second, 2)
                row["mpu6050_chip_temperature_celsius"] = rounded_or_blank(motion.chip_temperature_in_celsius, 2)
            if hw290_board.pressure_sensor is not None:
                pressure = hw290_board.pressure_sensor.read()
                row["bmp180_air_temperature_celsius"] = rounded_or_blank(pressure.air_temperature_in_celsius, 1)
                row["bmp180_pressure_hectopascals"] = rounded_or_blank(pressure.pressure_in_hectopascals, 2)
            if hw290_board.compass_sensor is not None:
                compass = hw290_board.compass_sensor.read()
                row["compass_heading_degrees"] = rounded_or_blank(compass.heading_in_degrees, 1)
        except (OSError, ValueError) as error:
            # A loose wire mid-run gives an OSError; log it and try again next cycle.
            print(f"HW-290 read failed this cycle: {error}")

    ads1115_board = connected_sensors.get("ads1115")
    if ads1115_board is not None:
        try:
            channel_voltages = ads1115_board.read_all_channels()
            row["ads1115_a0_volts"] = rounded_or_blank(channel_voltages.a0_volts, 4)
            row["ads1115_a1_volts"] = rounded_or_blank(channel_voltages.a1_volts, 4)
            row["ads1115_a2_volts"] = rounded_or_blank(channel_voltages.a2_volts, 4)
            row["ads1115_a3_volts"] = rounded_or_blank(channel_voltages.a3_volts, 4)
        except OSError as error:
            # A loose breadboard wire gives an OSError (TimeoutError is one too); try again next cycle.
            print(f"ADS1115 read failed this cycle: {error}")

    ultrasonic_sensor = connected_sensors.get("ultrasonic")
    if ultrasonic_sensor is not None:
        distance_in_centimetres = ultrasonic_sensor.read_distance_in_centimetres()
        row["ultrasonic_distance_centimetres"] = rounded_or_blank(distance_in_centimetres, 1)

    uno_bridge = connected_sensors.get("uno")
    if uno_bridge is not None:
        try:
            water_messages = [
                message for message in uno_bridge.read_all_waiting() if message.get("sensor") == "water"
            ]
            if water_messages:
                newest_water_message = water_messages[-1]
                row["water_sensor_raw_value"] = newest_water_message.get("raw_value", "")
                row["water_sensor_voltage"] = newest_water_message.get("voltage", "")
        except OSError as error:
            print(f"Arduino Uno read failed this cycle (cable unplugged?): {error}")

    return row


def database_rows_from_reading(row: dict) -> list[tuple[str, dict]]:
    """Split one CSV row into (sensor name, values) pairs for the database.

    Blank cells are left out, and a sensor with no values at all this cycle gets no row,
    so a missing or failed sensor is skipped rather than stored as zeros or guesses."""
    database_rows = []
    for sensor_name, field_to_column in DATABASE_SENSOR_FIELDS.items():
        sensor_values = {field_name: row[column_name] for field_name, column_name in field_to_column.items()
                         if row.get(column_name, "") != ""}
        if sensor_values:
            database_rows.append((sensor_name, sensor_values))
    return database_rows


def save_reading_to_database(database_connection, row: dict) -> list[str]:
    """Save one logging cycle. Returns the names of the sensors that were saved.
    Everything the logger reads comes from real hardware, so simulated is always 0 here."""
    saved_sensor_names = []
    for sensor_name, sensor_values in database_rows_from_reading(row):
        sajag_database.save_sensor_reading(database_connection, row["timestamp_local"], sensor_name,
                                           sensor_values, simulated=False)
        saved_sensor_names.append(sensor_name)
    return saved_sensor_names


def open_database():
    """Open the same SQLite file the web app uses (SAJAG_DB_PATH or raspberry_pi/data/sajag.db)."""
    database_path = sajag_database.database_path_from_environment()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    return sajag_database.connect(str(database_path)), database_path


def close_sensors(connected_sensors: dict) -> None:
    for sensor in connected_sensors.values():
        try:
            sensor.close()
        except Exception:  # closing must never stop the others from closing
            pass


def main() -> None:
    argument_parser = argparse.ArgumentParser(description="Sajag AgroGuard CSV data logger")
    argument_parser.add_argument("--interval", type=float, help="seconds between readings (overrides config.yaml)")
    argument_parser.add_argument("--once", action="store_true", help="take one reading and exit")
    argument_parser.add_argument("--no-database", action="store_true",
                                 help="write the CSV only, not the SQLite database")
    arguments = argument_parser.parse_args()

    config = load_config()
    log_interval_seconds = arguments.interval or float(config["logging"]["log_interval_seconds"])

    connected_sensors = connect_sensors(config)
    if not connected_sensors:
        print("No sensors connected - nothing to log. Check wiring and run the tests in tests/.")
        return

    log_folder = RASPBERRY_PI_FOLDER / config["logging"]["log_folder"]
    log_folder.mkdir(parents=True, exist_ok=True)
    log_file_path: Path = log_folder / f"agroguard_{datetime.now():%Y%m%d_%H%M%S}.csv"
    print(f"\nLogging every {log_interval_seconds:g} s to {log_file_path}. Press Ctrl+C to stop.")
    database_connection = None
    if not arguments.no_database:
        database_connection, database_path = open_database()
        print(f"Also saving each reading in the database {database_path}")
    print()

    try:
        with log_file_path.open("w", newline="", encoding="utf-8") as log_file:
            csv_writer = csv.DictWriter(log_file, fieldnames=CSV_COLUMNS)
            csv_writer.writeheader()
            while True:
                cycle_start_time = time.monotonic()
                row = take_one_reading(connected_sensors)
                csv_writer.writerow(row)
                # Flush every row so a sudden power cut in the field loses at most one reading.
                log_file.flush()
                if database_connection is not None:
                    save_reading_to_database(database_connection, row)
                print(
                    f"{row['timestamp_local']}  fix={row['gps_has_fix']}  "
                    f"distance={row['ultrasonic_distance_centimetres']} cm  "
                    f"water={row['water_sensor_raw_value']}  pressure={row['bmp180_pressure_hectopascals']} hPa"
                )
                if arguments.once:
                    break
                # Subtract the time spent reading so rows stay close to the chosen interval.
                time_spent_reading = time.monotonic() - cycle_start_time
                time.sleep(max(0.0, log_interval_seconds - time_spent_reading))
    except KeyboardInterrupt:
        print("\nLogger stopped by user.")
    finally:
        close_sensors(connected_sensors)
        if database_connection is not None:
            database_connection.close()
        print(f"Data saved in {log_file_path}")


if __name__ == "__main__":
    main()
