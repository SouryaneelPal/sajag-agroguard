"""NEO-6M GPS driver fed with hand-made NMEA sentences (no GPS module needed)."""

import pytest
import serial

from fake_hardware import FakeSerialPort, nmea_sentence
from sensors import gps_neo6m
from sensors.common import SensorNotFoundError
from sensors.gps_neo6m import GPSFix, GPSNeo6M, format_status_line, parse_whole_number_or_none

# 19 deg 04.1230' N, 072 deg 53.4560' E, fix quality 1, 8 satellites, 14.0 m altitude.
GGA_WITH_FIX = nmea_sentence("GPGGA,123519.00,1904.1230,N,07253.4560,E,1,08,0.9,14.0,M,-64.5,M,,")
GGA_NO_FIX = nmea_sentence("GPGGA,123520.00,,,,,0,00,99.99,,,,,,")
RMC_ACTIVE_10_KNOTS = nmea_sentence("GPRMC,123519.00,A,1904.1230,N,07253.4560,E,10.0,84.4,051226,,,A")
RMC_VOID = nmea_sentence("GPRMC,123521.00,V,,,,,,,051226,,,N")

# Exactly what our NEO-6M sent indoors on the Pi: no satellites heard at all.
GSV_NONE_IN_VIEW = nmea_sentence("GPGSV,1,1,00")
# Three satellites heard (number, elevation, azimuth, signal strength each); none strong enough yet.
GSV_THREE_IN_VIEW = nmea_sentence("GPGSV,1,1,03,05,45,120,,13,30,250,18,24,12,310,")
# Eleven satellites need three GSV lines (four per line). Every line repeats the total, 11.
GSV_ELEVEN_LINE_1 = nmea_sentence("GPGSV,3,1,11,02,62,302,32,05,45,120,28,07,10,040,,13,30,250,18")
GSV_ELEVEN_LINE_2 = nmea_sentence("GPGSV,3,2,11,15,55,080,35,18,20,190,22,20,05,330,,24,12,310,15")
GSV_ELEVEN_LINE_3 = nmea_sentence("GPGSV,3,3,11,29,40,010,30,30,08,150,,31,25,270,20")
# Two GLONASS satellites, as reported by modules that hear more than one system.
GLONASS_GSV_TWO_IN_VIEW = nmea_sentence("GLGSV,1,1,02,65,30,100,25,72,50,200,30")
# Exactly the "no fix" GGA from the Pi: quality 0, 0 in use, HDOP 99.99.
GGA_NO_FIX_FROM_PI = nmea_sentence("GPGGA,,,,,,0,00,99.99,,,,,,")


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
    assert fix.satellites_in_use == 8
    assert fix.horizontal_dilution_of_precision == 0.9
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


# ---------------- Satellites in view ($GPGSV) ----------------

def test_satellites_in_view_is_unknown_before_any_gsv_sentence(monkeypatch: pytest.MonkeyPatch) -> None:
    fix = make_gps(monkeypatch, [GGA_NO_FIX_FROM_PI]).update(time_budget_seconds=0.05)
    assert fix.satellites_in_view is None  # unknown, not "0"
    assert fix.satellites_in_use == 0


def test_indoor_sentences_from_the_pi_give_zero_in_view(monkeypatch: pytest.MonkeyPatch) -> None:
    fix = make_gps(monkeypatch, [GGA_NO_FIX_FROM_PI, GSV_NONE_IN_VIEW]).update(time_budget_seconds=0.05)
    assert fix.has_fix is False
    assert fix.satellites_in_view == 0
    assert fix.satellites_in_use == 0
    assert fix.horizontal_dilution_of_precision == 99.99


def test_satellites_heard_before_a_fix_are_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    fix = make_gps(monkeypatch, [GGA_NO_FIX_FROM_PI, GSV_THREE_IN_VIEW]).update(time_budget_seconds=0.05)
    assert fix.has_fix is False
    assert fix.satellites_in_view == 3
    assert fix.satellites_in_use == 0


def test_multi_line_gsv_is_not_added_up_three_times(monkeypatch: pytest.MonkeyPatch) -> None:
    gps_receiver = make_gps(monkeypatch, [GSV_ELEVEN_LINE_1, GSV_ELEVEN_LINE_2, GSV_ELEVEN_LINE_3])
    assert gps_receiver.update(time_budget_seconds=0.05).satellites_in_view == 11


def test_newest_gsv_replaces_the_old_count(monkeypatch: pytest.MonkeyPatch) -> None:
    # The antenna was carried indoors: 11 in view, then none.
    gps_receiver = make_gps(monkeypatch, [GSV_ELEVEN_LINE_1, GSV_NONE_IN_VIEW])
    assert gps_receiver.update(time_budget_seconds=0.05).satellites_in_view == 0


def test_satellite_systems_are_added_together(monkeypatch: pytest.MonkeyPatch) -> None:
    gps_receiver = make_gps(monkeypatch, [GSV_THREE_IN_VIEW, GLONASS_GSV_TWO_IN_VIEW])
    assert gps_receiver.update(time_budget_seconds=0.05).satellites_in_view == 5


@pytest.mark.parametrize(
    ("field_text", "expected_number"), [("08", 8), ("00", 0), ("", None), (None, None), ("x", None)]
)
def test_whole_number_fields(field_text: str | None, expected_number: int | None) -> None:
    assert parse_whole_number_or_none(field_text) == expected_number


# ---------------- Status line printed by the test script ----------------

def test_status_line_without_a_fix() -> None:
    fix = GPSFix(has_fix=False, satellites_in_view=3, satellites_in_use=0)
    assert format_status_line(fix, 120) == "No fix yet | satellites in view: 3 | in use: 0 | sentences: 120"


def test_status_line_shows_question_marks_when_nothing_is_known_yet() -> None:
    expected_line = "No fix yet | satellites in view: ? | in use: ? | sentences: 0"
    assert format_status_line(GPSFix(has_fix=False), 0) == expected_line


def test_status_line_with_a_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    gps_receiver = make_gps(monkeypatch, [GGA_WITH_FIX, GSV_ELEVEN_LINE_1])
    fix = gps_receiver.update(time_budget_seconds=0.05)
    assert format_status_line(fix, gps_receiver.sentences_received) == (
        "FIX | UTC 12:35:19 | latitude 19.068717 | longitude 72.890933 | in use: 8 (in view: 11) | HDOP 0.9"
    )
