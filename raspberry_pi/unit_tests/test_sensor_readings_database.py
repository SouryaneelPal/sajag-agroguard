"""Sensor readings in SQLite: data_logger.py saves real readings, GET /api/readings/latest shows them.

Uses the same fake sensors as test_data_logger_rows.py, so no hardware is needed.
"""

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

import data_logger
from app import db
from app.main import create_app
from sensors.gps_neo6m import GPSFix
from test_data_logger_rows import FakeGPS, FakeUltrasonic, FakeUno, make_fake_hw290


def saved_rows(database_connection: sqlite3.Connection) -> list[tuple]:
    return database_connection.execute(
        "SELECT timestamp, sensor, values_json, simulated FROM sensor_readings ORDER BY id").fetchall()


def test_rows_are_written_per_sensor_with_simulated_zero(tmp_path) -> None:
    database_connection = db.connect(str(tmp_path / "readings.db"))
    connected_sensors = {
        "gps": FakeGPS(GPSFix(has_fix=True, latitude_in_degrees=19.068717, longitude_in_degrees=72.890933,
                              altitude_in_metres=14.0, satellites_in_view=11, satellites_in_use=8,
                              horizontal_dilution_of_precision=0.9)),
        "hw290": make_fake_hw290(),
        "ultrasonic": FakeUltrasonic(36.2),
        "uno": FakeUno([{"sensor": "water", "raw_value": 277, "voltage": 1.35}]),
    }
    row = data_logger.take_one_reading(connected_sensors)

    saved_sensor_names = data_logger.save_reading_to_database(database_connection, row)

    assert saved_sensor_names == ["gps", "mpu6050", "bmp180", "hmc5883l", "hcsr04", "water_sensor"]
    rows_by_sensor = {sensor: (timestamp, json.loads(values_json), simulated)
                      for timestamp, sensor, values_json, simulated in saved_rows(database_connection)}
    assert all(simulated == 0 for _, _, simulated in rows_by_sensor.values())
    assert all(timestamp == row["timestamp_local"] for timestamp, _, _ in rows_by_sensor.values())
    assert rows_by_sensor["hcsr04"][1] == {"distance_centimetres": 36.2}
    assert rows_by_sensor["water_sensor"][1] == {"raw_value": 277, "voltage": 1.35}
    assert rows_by_sensor["gps"][1]["latitude_degrees"] == 19.068717
    assert rows_by_sensor["bmp180"][1] == {"air_temperature_celsius": 28.4, "pressure_hectopascals": 1009.87}


def test_missing_and_silent_sensors_are_skipped_not_invented(tmp_path) -> None:
    database_connection = db.connect(str(tmp_path / "partial.db"))
    # HW-290 not connected at all (not soldered yet), ultrasonic got no echo,
    # Uno sent nothing this cycle, GPS has no fix yet.
    connected_sensors = {
        "ultrasonic": FakeUltrasonic(None),
        "uno": FakeUno([]),
        "gps": FakeGPS(GPSFix(has_fix=False, satellites_in_view=3, satellites_in_use=0)),
    }
    row = data_logger.take_one_reading(connected_sensors)

    saved_sensor_names = data_logger.save_reading_to_database(database_connection, row)

    assert saved_sensor_names == ["gps"]
    gps_values = json.loads(saved_rows(database_connection)[0][2])
    assert gps_values == {"has_fix": False, "satellites_in_use": 0, "satellites_in_view": 3}
    assert "latitude_degrees" not in gps_values                      # no fix -> no position at all


def test_nothing_connected_saves_nothing(tmp_path) -> None:
    database_connection = db.connect(str(tmp_path / "empty.db"))
    assert data_logger.save_reading_to_database(database_connection, data_logger.take_one_reading({})) == []
    assert saved_rows(database_connection) == []
    with pytest.raises(ValueError):
        db.save_sensor_reading(database_connection, "2026-12-09T10:00:00+05:30", "hcsr04", {})


def test_logger_main_writes_csv_and_database(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    database_path = tmp_path / "data" / "logger.db"                  # folder does not exist yet
    monkeypatch.setenv("SAJAG_DB_PATH", str(database_path))
    monkeypatch.setattr(data_logger, "connect_sensors", lambda config: {"ultrasonic": FakeUltrasonic(12.0)})
    monkeypatch.setattr(data_logger, "RASPBERRY_PI_FOLDER", tmp_path)
    monkeypatch.setattr("sys.argv", ["data_logger.py", "--once"])

    data_logger.main()

    assert len(list((tmp_path / "logs").glob("agroguard_*.csv"))) == 1
    stored = saved_rows(db.connect(str(database_path)))
    assert [(sensor, json.loads(values_json), simulated) for _, sensor, values_json, simulated in stored] == [
        ("hcsr04", {"distance_centimetres": 12.0}, 0)]


def test_logger_no_database_flag_writes_csv_only(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    database_path = tmp_path / "should_not_exist.db"
    monkeypatch.setenv("SAJAG_DB_PATH", str(database_path))
    monkeypatch.setattr(data_logger, "connect_sensors", lambda config: {"ultrasonic": FakeUltrasonic(12.0)})
    monkeypatch.setattr(data_logger, "RASPBERRY_PI_FOLDER", tmp_path)
    monkeypatch.setattr("sys.argv", ["data_logger.py", "--once", "--no-database"])

    data_logger.main()

    assert not database_path.exists()


def test_latest_readings_endpoint_returns_newest_real_reading_per_sensor(tmp_path) -> None:
    database_path = str(tmp_path / "api.db")
    database_connection = db.connect(database_path)
    db.save_sensor_reading(database_connection, "2026-12-09T10:00:00+05:30", "hcsr04", {"distance_centimetres": 30.1})
    db.save_sensor_reading(database_connection, "2026-12-09T10:00:05+05:30", "hcsr04", {"distance_centimetres": 29.5})
    db.save_sensor_reading(database_connection, "2026-12-09T10:00:05+05:30", "water_sensor",
                           {"raw_value": 0, "voltage": 0.0})
    # A simulated row is newer but must never be shown as the latest real reading.
    db.save_sensor_reading(database_connection, "2026-12-09T10:00:10+05:30", "hcsr04",
                           {"distance_centimetres": 999.0}, simulated=True)
    db.save_sensor_reading(database_connection, "2026-12-09T10:00:10+05:30", "bmp180",
                           {"pressure_hectopascals": 1000.0}, simulated=True)

    latest = TestClient(create_app(database_path)).get("/api/readings/latest").json()

    # age_seconds depends on today's date, so it is checked separately.
    reading_ages = {sensor_name: reading.pop("age_seconds") for sensor_name, reading in latest.items()}
    assert latest == {
        "hcsr04": {"timestamp": "2026-12-09T10:00:05+05:30", "values": {"distance_centimetres": 29.5},
                   "simulated": False},
        "water_sensor": {"timestamp": "2026-12-09T10:00:05+05:30", "values": {"raw_value": 0, "voltage": 0.0},
                         "simulated": False, "level": "dry"},
    }
    assert all(isinstance(age_seconds, int) for age_seconds in reading_ages.values())


def test_latest_readings_endpoint_is_empty_before_anything_is_logged(tmp_path) -> None:
    assert TestClient(create_app(str(tmp_path / "fresh.db"))).get("/api/readings/latest").json() == {}


def test_latest_readings_endpoint_hides_the_gps_position_until_login_exists(tmp_path) -> None:
    database_path = str(tmp_path / "gps_hidden.db")
    database_connection = db.connect(database_path)
    db.save_sensor_reading(database_connection, "2026-12-09T10:00:00+05:30", "gps",
                           {"has_fix": True, "latitude_degrees": 19.068717, "longitude_degrees": 72.890933})
    db.save_sensor_reading(database_connection, "2026-12-09T10:00:00+05:30", "hcsr04", {"distance_centimetres": 29.5})
    db.save_sensor_reading(database_connection, "2026-12-09T10:00:00+05:30", "water_sensor",
                           {"raw_value": 0, "voltage": 0.0})

    response_text = TestClient(create_app(database_path)).get("/api/readings/latest").text

    latest = json.loads(response_text)
    assert set(latest) == {"gps", "hcsr04", "water_sensor"}
    # Only "has a fix" is shown for GPS; the position is not.
    assert latest["gps"]["values"] == {"has_fix": True}
    assert "19.068717" not in response_text and "72.890933" not in response_text
    # The position is still kept in the database; it is only hidden from the API.
    assert db.latest_real_sensor_readings(database_connection)["gps"]["values"]["latitude_degrees"] == 19.068717
