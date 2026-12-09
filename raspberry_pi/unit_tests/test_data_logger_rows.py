"""data_logger.py row building with fake sensors: missing data must give blank cells, never crashes."""

from types import SimpleNamespace

import pytest

import data_logger
from sensors.gps_neo6m import GPSFix
from sensors.hw290_motion import CompassReading, MotionReading, PressureReading


class FakeGPS:
    def __init__(self, fix: GPSFix) -> None:
        self.fix = fix

    def update(self, time_budget_seconds: float) -> GPSFix:
        return self.fix


class FakeUno:
    def __init__(self, messages: list[dict]) -> None:
        self.messages = messages

    def read_all_waiting(self) -> list[dict]:
        return self.messages


class FakeUltrasonic:
    def __init__(self, distance_in_centimetres: float | None) -> None:
        self.distance_in_centimetres = distance_in_centimetres

    def read_distance_in_centimetres(self) -> float | None:
        return self.distance_in_centimetres


def make_fake_hw290() -> SimpleNamespace:
    motion = MotionReading(0.01, -0.02, 0.99, 0.5, -0.25, 0.0, 30.123)
    pressure = PressureReading(28.4, 1009.87, 30.0)
    compass = CompassReading(0.1, 0.1, 0.0, 45.0)
    return SimpleNamespace(
        motion_sensor=SimpleNamespace(read=lambda: motion),
        pressure_sensor=SimpleNamespace(read=lambda: pressure),
        compass_sensor=SimpleNamespace(read=lambda: compass),
    )


def test_row_always_has_every_column_even_with_no_sensors() -> None:
    row = data_logger.take_one_reading({})
    assert list(row) == data_logger.CSV_COLUMNS
    assert row["timestamp_local"] != ""
    assert all(row[column] == "" for column in data_logger.CSV_COLUMNS[1:])


def test_full_row_with_every_sensor_present() -> None:
    connected_sensors = {
        "gps": FakeGPS(GPSFix(has_fix=True, latitude_in_degrees=19.068717, longitude_in_degrees=72.890933,
                              altitude_in_metres=14.0, satellites_in_view=11, satellites_in_use=8,
                              horizontal_dilution_of_precision=0.9)),
        "hw290": make_fake_hw290(),
        "ultrasonic": FakeUltrasonic(42.5),
        "uno": FakeUno([{"sensor": "water", "raw_value": 100, "voltage": 0.49},
                        {"sensor": "water", "raw_value": 300, "voltage": 1.47}]),
    }

    row = data_logger.take_one_reading(connected_sensors)

    assert row["latitude_degrees"] == 19.068717
    assert row["gps_satellites_in_use"] == 8
    assert row["gps_satellites_in_view"] == 11
    assert row["gps_hdop"] == 0.9
    assert row["acceleration_z_g"] == 0.99
    assert row["mpu6050_chip_temperature_celsius"] == 30.12
    assert row["bmp180_pressure_hectopascals"] == 1009.87
    assert row["compass_heading_degrees"] == 45.0
    assert row["ultrasonic_distance_centimetres"] == 42.5
    assert row["water_sensor_raw_value"] == 300  # the newest message wins


def test_no_gps_fix_leaves_position_blank() -> None:
    fix_without_position = GPSFix(has_fix=False, satellites_in_view=5, satellites_in_use=2)
    row = data_logger.take_one_reading({"gps": FakeGPS(fix_without_position)})
    assert row["gps_has_fix"] is False
    assert row["gps_satellites_in_use"] == 2
    assert row["gps_satellites_in_view"] == 5
    assert row["latitude_degrees"] == "" and row["longitude_degrees"] == ""


def test_a_sensor_failing_mid_run_does_not_crash_the_logger(capsys: pytest.CaptureFixture) -> None:
    def loose_wire():
        raise OSError(121, "Remote I/O error")

    broken_hw290 = SimpleNamespace(
        motion_sensor=SimpleNamespace(read=loose_wire), pressure_sensor=None, compass_sensor=None
    )

    row = data_logger.take_one_reading({"hw290": broken_hw290, "ultrasonic": FakeUltrasonic(None)})

    assert row["acceleration_x_g"] == ""
    assert row["ultrasonic_distance_centimetres"] == ""
    assert "HW-290 read failed" in capsys.readouterr().out


def test_logger_exits_politely_when_nothing_is_connected(monkeypatch: pytest.MonkeyPatch,
                                                         capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setattr(data_logger, "connect_sensors", lambda config: {})
    monkeypatch.setattr("sys.argv", ["data_logger.py", "--once"])
    data_logger.main()
    assert "No sensors connected" in capsys.readouterr().out


def test_logger_writes_a_csv_file(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(data_logger, "connect_sensors", lambda config: {"ultrasonic": FakeUltrasonic(12.0)})
    monkeypatch.setattr(data_logger, "RASPBERRY_PI_FOLDER", tmp_path)
    monkeypatch.setattr("sys.argv", ["data_logger.py", "--once"])

    data_logger.main()

    csv_files = list((tmp_path / "logs").glob("agroguard_*.csv"))
    assert len(csv_files) == 1
    header_line, data_line = csv_files[0].read_text().splitlines()
    assert header_line.split(",") == data_logger.CSV_COLUMNS
    assert data_line.split(",")[data_logger.CSV_COLUMNS.index("ultrasonic_distance_centimetres")] == "12.0"
