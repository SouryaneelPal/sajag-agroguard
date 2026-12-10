"""GET /api/readings/latest, as the Live sensors screen uses it.

Two programs write sensor readings into the same table: data_logger.py (distance, GPS, ...)
and, with SAJAG_VALVE=uno, the backend itself (the Uno's water readings). The endpoint must
return the newest reading of each, say how old it is, call the water sensor Wet or Dry,
and never show the GPS position.
"""

import json
from datetime import datetime, timedelta, timezone

import data_logger
from app import db
from app.main import describe_latest_readings, reading_age_seconds, water_wet_threshold_raw_value
from sensors.gps_neo6m import GPSFix
from test_approve_drives_valve import WATER_LINE, make_app_with_fake_uno
from test_data_logger_rows import FakeGPS, FakeUltrasonic

INDIA_TIME = timezone(timedelta(hours=5, minutes=30))
# Made-up test coordinates (a point in the sea), never a real place we use.
TEST_LATITUDE = 11.111111
TEST_LONGITUDE = 22.222222


def logger_reading(distance_in_centimetres, gps_fix=None):
    """One logging cycle as data_logger.py takes it, with fake sensors."""
    connected_sensors = {"ultrasonic": FakeUltrasonic(distance_in_centimetres)}
    if gps_fix is not None:
        connected_sensors["gps"] = FakeGPS(gps_fix)
    return data_logger.take_one_reading(connected_sensors)


def gps_fix_with_position():
    return GPSFix(has_fix=True, latitude_in_degrees=TEST_LATITUDE, longitude_in_degrees=TEST_LONGITUDE,
                  altitude_in_metres=14.0, satellites_in_view=11, satellites_in_use=8,
                  horizontal_dilution_of_precision=0.9)


# ---------------- the helpers
def test_reading_age_uses_the_pi_clock():
    now = datetime(2026, 12, 10, 10, 0, 40, tzinfo=INDIA_TIME)
    assert reading_age_seconds("2026-12-10T10:00:00+05:30", now) == 40
    # The same moment written in another time zone is still 40 s old.
    assert reading_age_seconds("2026-12-10T04:30:00+00:00", now) == 40


def test_reading_age_is_unknown_for_a_bad_or_zoneless_timestamp():
    assert reading_age_seconds("not a time") is None
    assert reading_age_seconds("2026-12-10T10:00:00") is None    # no UTC offset: cannot compare
    assert reading_age_seconds(None) is None


def test_water_level_is_wet_or_dry_from_the_raw_value():
    def level_for(water_values):
        latest = {"water_sensor": {"timestamp": "2026-12-10T10:00:00+05:30", "values": water_values,
                                   "simulated": False}}
        return describe_latest_readings(latest, wet_threshold_raw_value=100)["water_sensor"]["level"]

    assert level_for({"raw_value": 0, "voltage": 0.0}) == "dry"
    assert level_for({"raw_value": 99}) == "dry"
    assert level_for({"raw_value": 100}) == "wet"
    assert level_for({"raw_value": 277, "voltage": 1.35}) == "wet"
    # No number to judge by: say nothing rather than guess.
    assert level_for({"voltage": 1.2}) is None
    assert level_for({"raw_value": True}) is None


def test_gps_keeps_only_fix_and_satellites():
    latest = {"gps": {"timestamp": "2026-12-10T10:00:00+05:30", "simulated": False,
                      "values": {"has_fix": True, "latitude_degrees": TEST_LATITUDE,
                                 "longitude_degrees": TEST_LONGITUDE, "altitude_metres": 14.0,
                                 "satellites_in_use": 8, "satellites_in_view": 11, "hdop": 0.9}}}

    gps_reading = describe_latest_readings(latest, wet_threshold_raw_value=100)["gps"]

    assert gps_reading["values"] == {"has_fix": True, "satellites_in_use": 8, "satellites_in_view": 11}


def test_gps_with_nothing_allowed_left_is_left_out():
    latest = {"gps": {"timestamp": "2026-12-10T10:00:00+05:30", "simulated": False,
                      "values": {"latitude_degrees": TEST_LATITUDE, "longitude_degrees": TEST_LONGITUDE}}}
    assert describe_latest_readings(latest, wet_threshold_raw_value=100) == {}


def test_wet_threshold_sits_between_the_measured_dry_and_wet_values():
    # docs/hardware_status.md, 9 Dec 2026: dry read 0, wet read 221 to 285.
    assert 0 < water_wet_threshold_raw_value() < 221


# ---------------- the endpoint, with both writers
def test_newest_of_each_sensor_from_the_logger_and_the_backend(tmp_path, monkeypatch):
    # The backend owns a (fake) Uno; the logger writes through its OWN connection to the
    # same file, exactly like the two services on the Pi.
    client, fake_port, _ = make_app_with_fake_uno(tmp_path, monkeypatch, {})
    logger_connection = db.connect(str(tmp_path / "valve.db"))

    data_logger.save_reading_to_database(logger_connection, logger_reading(36.2, gps_fix_with_position()))
    fake_port.lines_still_to_send.append(WATER_LINE)
    client.app.state.valve.run_one_cycle()                     # the backend saves the Uno's water reading
    # Some backend work in between (a dose is proposed and audited), then a newer distance.
    assert client.post("/api/dose/propose", json={"zone": 7, "now_pct": 20}).status_code == 200
    data_logger.save_reading_to_database(logger_connection, logger_reading(29.5))

    response = client.get("/api/readings/latest")
    latest = response.json()

    assert set(latest) == {"hcsr04", "water_sensor", "gps"}
    assert latest["hcsr04"]["values"] == {"distance_centimetres": 29.5}      # the newer of the two
    assert latest["water_sensor"]["values"] == {"raw_value": 312, "voltage": 1.52}
    assert latest["water_sensor"]["level"] == "wet"
    assert latest["gps"]["values"] == {"has_fix": True, "satellites_in_use": 8, "satellites_in_view": 11}
    for reading in latest.values():
        assert reading["simulated"] is False
        assert isinstance(reading["age_seconds"], int) and 0 <= reading["age_seconds"] < 60
    # The position is in the database, but nowhere in the answer.
    assert str(TEST_LATITUDE) not in response.text and str(TEST_LONGITUDE) not in response.text
    stored_gps_values = json.loads(logger_connection.execute(
        "SELECT values_json FROM sensor_readings WHERE sensor='gps'").fetchone()[0])
    assert stored_gps_values["latitude_degrees"] == TEST_LATITUDE


def test_a_newer_backend_water_reading_replaces_an_older_logger_one(tmp_path, monkeypatch):
    """If the logger saved a water reading earlier (before SAJAG_VALVE=uno was set), the
    backend's later Uno reading is the one shown."""
    client, fake_port, _ = make_app_with_fake_uno(tmp_path, monkeypatch, {})
    logger_connection = db.connect(str(tmp_path / "valve.db"))
    db.save_sensor_reading(logger_connection, "2026-12-10T09:00:00+05:30", "water_sensor",
                           {"raw_value": 0, "voltage": 0.0})

    fake_port.lines_still_to_send.append(WATER_LINE)
    client.app.state.valve.run_one_cycle()

    water_reading = client.get("/api/readings/latest").json()["water_sensor"]
    assert water_reading["values"]["raw_value"] == 312 and water_reading["level"] == "wet"


def test_a_sensor_that_never_sent_anything_is_simply_missing(tmp_path, monkeypatch):
    """The screen shows "No reading yet" for a missing sensor, so it must not be a zero."""
    client, _, _ = make_app_with_fake_uno(tmp_path, monkeypatch, {})
    logger_connection = db.connect(str(tmp_path / "valve.db"))
    data_logger.save_reading_to_database(logger_connection, logger_reading(None))   # HC-SR04 gave no echo

    assert client.get("/api/readings/latest").json() == {}
