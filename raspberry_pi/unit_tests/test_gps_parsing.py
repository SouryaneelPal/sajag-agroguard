"""NEO-6M GPS driver fed with hand-made NMEA sentences (no GPS module needed)."""

import pytest
import serial

from fake_hardware import FakeSerialPort, nmea_sentence
from sensors import gps_neo6m
from sensors.common import SensorNotFoundError
from sensors.gps_neo6m import GPSNeo6M

# 19 deg 04.1230' N, 072 deg 53.4560' E, fix quality 1, 8 satellites, 14.0 m altitude.
GGA_WITH_FIX = nmea_sentence("GPGGA,123519.00,1904.1230,N,07253.4560,E,1,08,0.9,14.0,M,-64.5,M,,")
GGA_NO_FIX = nmea_sentence("GPGGA,123520.00,,,,,0,00,99.99,,,,,,")
RMC_ACTIVE_10_KNOTS = nmea_sentence("GPRMC,123519.00,A,1904.1230,N,07253.4560,E,10.0,84.4,051226,,,A")
RMC_VOID = nmea_sentence("GPRMC,123521.00,V,,,,,,,051226,,,N")


def make_gps(monkeypatch: pytest.MonkeyPatch, lines: list[bytes]) -> GPSNeo6M:
    fake_port = FakeSerialPort(lines)
    monkeypatch.setattr(gps_neo6m.serial, "Serial", lambda *args, **kwargs: fake_port)
    return GPSNeo6M("/dev/fake-gps", 9600)


def test_fix_gives_decimal_degrees(monkeypatch: pytest.MonkeyPatch) -> None:
    gps_receiver = make_gps(monkeypatch, [GGA_WITH_FIX, RMC_ACTIVE_10_KNOTS])

    fix = gps_receiver.update(time_budget_seconds=0.05)

    assert fix.has_fix is True
    assert fix.latitude_in_degrees == pytest.approx(19 + 4.123 / 60, abs=1e-6)
    assert fix.longitude_in_degrees == pytest.approx(72 + 53.456 / 60, abs=1e-6)
    assert fix.number_of_satellites == 8
    assert fix.altitude_in_metres == 14.0
    assert fix.speed_in_kilometres_per_hour == pytest.approx(18.52)


def test_no_fix_never_invents_a_position(monkeypatch: pytest.MonkeyPatch) -> None:
    fix = make_gps(monkeypatch, [GGA_NO_FIX]).update(time_budget_seconds=0.05)
    assert fix.has_fix is False
    assert fix.latitude_in_degrees is None
    assert fix.longitude_in_degrees is None


def test_losing_the_fix_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    fix = make_gps(monkeypatch, [GGA_WITH_FIX, RMC_VOID]).update(time_budget_seconds=0.05)
    assert fix.has_fix is False


def test_corrupted_and_partial_lines_are_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    corrupted_checksum = GGA_WITH_FIX.replace(b"*", b"0*")  # body changed, checksum now wrong
    half_sentence = b"53.4560,E,1,08,0.9,14.0,M\r\n"         # what you get mid-sentence
    gps_receiver = make_gps(monkeypatch, [half_sentence, corrupted_checksum, b"\xff\xfe\r\n"])

    fix = gps_receiver.update(time_budget_seconds=0.05)

    assert fix.has_fix is False
    assert gps_receiver.sentences_received == 0


def test_missing_serial_port_gives_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def port_that_does_not_exist(*args, **kwargs):
        raise serial.SerialException("could not open port")

    monkeypatch.setattr(gps_neo6m.serial, "Serial", port_that_does_not_exist)
    with pytest.raises(SensorNotFoundError, match="Cannot open GPS serial port"):
        GPSNeo6M("/dev/serial0")
