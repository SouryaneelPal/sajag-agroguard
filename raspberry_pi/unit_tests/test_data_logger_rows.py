"""data_logger.py row building with fake sensors: missing data must give blank cells, never crashes."""

from pathlib import Path
from types import SimpleNamespace

import pytest

import data_logger
from app import db as sajag_database
from fake_hardware import FakeADS1115Bus, FakeI2CBus
from sensors import ads1115_adc
from sensors.common import SensorNotFoundError, load_config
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


# ---------------- the backend owns the Uno when SAJAG_VALVE=uno
def connect_with_only_the_uno_possible(monkeypatch, sensor_classes_left_real=()):
    def sensor_not_connected(*arguments, **keyword_arguments):
        raise SensorNotFoundError("not connected in this test")
    for sensor_class_name in ("HW290Module", "ADS1115Board", "GPSNeo6M", "UltrasonicHCSR04"):
        if sensor_class_name in sensor_classes_left_real:
            continue
        monkeypatch.setattr(data_logger, sensor_class_name, sensor_not_connected)
    uno_opened = []
    monkeypatch.setattr(data_logger, "UnoSerialBridge",
                        lambda *arguments, **keyword_arguments: uno_opened.append(arguments) or object())
    return data_logger.connect_sensors(load_config()), uno_opened


def test_data_logger_skips_the_uno_when_the_backend_owns_it(monkeypatch, capsys):
    monkeypatch.setenv("SAJAG_VALVE", "uno")

    connected_sensors, uno_opened = connect_with_only_the_uno_possible(monkeypatch)

    assert "uno" not in connected_sensors and uno_opened == []
    assert "SAJAG_VALVE=uno, so the backend owns its serial port" in capsys.readouterr().out


def test_data_logger_still_reads_the_uno_otherwise(monkeypatch):
    connected_sensors, uno_opened = connect_with_only_the_uno_possible(monkeypatch)
    assert "uno" in connected_sensors and len(uno_opened) == 1


# ---------------- the ADS1115 (raw ADC volts, for testing until the gas sensor arrives)
def test_ads1115_volts_go_into_the_row_and_the_database(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    fake_bus = FakeADS1115Bus({0: 3.2946, 1: 0.6, 2: 0.0, 3: 1.25})
    monkeypatch.setattr(ads1115_adc, "SMBus", lambda bus_number: fake_bus)
    ads1115_board = ads1115_adc.ADS1115Board(load_config()["ads1115_adc"])

    row = data_logger.take_one_reading({"ads1115": ads1115_board})

    assert [row[f"ads1115_a{channel}_volts"] for channel in range(4)] == pytest.approx(
        [3.2946, 0.6, 0.0, 1.25], abs=0.0002)
    assert row["ads1115_a2_volts"] == 0.0           # a real 0 V reading is kept, not left blank
    database_connection = sajag_database.connect(str(tmp_path / "logger.db"))
    assert data_logger.save_reading_to_database(database_connection, row) == ["ads1115"]
    saved_values = sajag_database.latest_real_sensor_readings(database_connection)["ads1115"]["values"]
    assert set(saved_values) == {"a0_volts", "a1_volts", "a2_volts", "a3_volts"}


def test_ads1115_failing_mid_run_leaves_blanks_not_numbers(capsys: pytest.CaptureFixture) -> None:
    def loose_wire():
        raise OSError(121, "Remote I/O error")

    row = data_logger.take_one_reading({"ads1115": SimpleNamespace(read_all_channels=loose_wire)})

    assert all(row[f"ads1115_a{channel}_volts"] == "" for channel in range(4))
    assert "ADS1115 read failed this cycle" in capsys.readouterr().out
    assert data_logger.database_rows_from_reading(row) == []     # nothing saved, nothing made up


def test_missing_ads1115_is_skipped_and_the_others_still_connect(monkeypatch, capsys) -> None:
    monkeypatch.setattr(ads1115_adc, "SMBus", lambda bus_number: FakeI2CBus({}))     # no chip on the bus
    connected_sensors, uno_opened = connect_with_only_the_uno_possible(
        monkeypatch, sensor_classes_left_real=("ADS1115Board",))

    assert "ads1115" not in connected_sensors and "uno" in connected_sensors
    assert "[skip]    ADS1115: ADS1115 not found at I2C address 0x48" in capsys.readouterr().out


def test_app_does_not_show_the_adc_volts_yet() -> None:
    # Saved for testing only; the app gets rows for them once the MiCS-6814 is wired.
    ui_page = (Path(__file__).resolve().parents[2] / "docs" / "ui-prototype.html").read_text()
    assert "ads1115" not in ui_page.lower()

