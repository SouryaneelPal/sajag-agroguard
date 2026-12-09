"""u-blox NEO-6M GPS (GY-GPS6MV2 board) driver.

Wiring (GPS board -> Raspberry Pi 4, physical pin numbers):
    VCC -> pin 2 (5 V)        the GY-GPS6MV2 has its own 3.3 V regulator
    GND -> pin 6 (GND)
    TX  -> pin 10 (GPIO15, Pi RXD)   GPS transmits, Pi receives
    RX  -> pin 8  (GPIO14, Pi TXD)   optional; only needed to send config commands
The GPS TX line idles at 3.3 V on this board, so it is safe for the Pi's RX pin.

Serial: /dev/serial0 at 9600 baud (the module's factory default).
The module sends NMEA text sentences once per second. The ones we use:
    $GPGGA - position, fix quality, satellites IN USE, HDOP (accuracy), altitude
    $GPRMC - valid/void status and speed
    $GPGSV - satellites IN VIEW (all the module can hear, even before it has a fix)
Indoors it usually has NO fix: take it outside with a clear view of the sky.
A cold start can take several minutes. The blue LED on the board blinks once a fix is found.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from sensors.common import SensorNotFoundError

try:
    import pynmea2
    import serial
except ImportError:
    # Reported later by GPSNeo6M so the data logger can skip GPS and continue.
    pynmea2 = None
    serial = None


@dataclass
class GPSFix:
    has_fix: bool
    latitude_in_degrees: float | None = None     # positive = north
    longitude_in_degrees: float | None = None    # positive = east
    altitude_in_metres: float | None = None
    # "In view" = satellites the module can hear. "In use" = the ones good enough
    # to calculate the position. In view rises first; a fix needs at least 3-4 in use.
    satellites_in_view: int | None = None        # None until the first $GPGSV arrives
    satellites_in_use: int | None = None
    # HDOP = horizontal dilution of precision: how well spread out the satellites are.
    # Smaller is better: below 2 is good, 99.99 means "no position at all".
    horizontal_dilution_of_precision: float | None = None
    speed_in_kilometres_per_hour: float | None = None
    utc_time_text: str | None = None


def parse_whole_number_or_none(field_text: str | None) -> int | None:
    """Turn an NMEA field such as "08" into 8. An empty field means "unknown", so return None."""
    if field_text is None or field_text.strip() == "":
        return None
    try:
        return int(field_text)
    except ValueError:
        return None


def parse_decimal_number_or_none(field_text: str | None) -> float | None:
    """Turn an NMEA field such as "0.9" into 0.9, or None if the field is empty or broken."""
    if field_text is None or field_text.strip() == "":
        return None
    try:
        return float(field_text)
    except ValueError:
        return None


def format_status_line(fix: GPSFix, sentences_received: int) -> str:
    """One human-readable line for the test script, e.g.
    "No fix yet | satellites in view: 3 | in use: 0 | sentences: 120"
    """
    # Show "?" instead of a made-up 0 when the GPS has not told us yet.
    in_view_text = "?" if fix.satellites_in_view is None else str(fix.satellites_in_view)
    in_use_text = "?" if fix.satellites_in_use is None else str(fix.satellites_in_use)
    if not fix.has_fix:
        return (f"No fix yet | satellites in view: {in_view_text} | in use: {in_use_text} "
                f"| sentences: {sentences_received}")
    hdop_text = "?" if fix.horizontal_dilution_of_precision is None else f"{fix.horizontal_dilution_of_precision:.1f}"
    return (f"FIX | UTC {fix.utc_time_text or '?'} | latitude {fix.latitude_in_degrees:.6f} "
            f"| longitude {fix.longitude_in_degrees:.6f} | in use: {in_use_text} (in view: {in_view_text}) "
            f"| HDOP {hdop_text}")


class GPSNeo6M:
    KNOTS_TO_KILOMETRES_PER_HOUR = 1.852

    def __init__(self, serial_port: str = "/dev/serial0", baud_rate: int = 9600,
                 read_timeout_seconds: float = 1.0) -> None:
        if serial is None or pynmea2 is None:
            raise SensorNotFoundError(
                "pyserial or pynmea2 is not installed. Run setup_pi.sh and activate the venv."
            )
        try:
            self.serial_connection = serial.Serial(serial_port, baud_rate, timeout=read_timeout_seconds)
        except serial.SerialException as serial_error:
            raise SensorNotFoundError(
                f"Cannot open GPS serial port {serial_port}. Enable the serial port with "
                "setup_pi.sh (login console OFF, hardware ON) and reboot."
            ) from serial_error
        # Start with "no fix" so callers never see made-up coordinates.
        self.latest_fix = GPSFix(has_fix=False)
        self.sentences_received = 0
        # Satellites in view, kept separately for each satellite system ("GP" = GPS,
        # "GL" = GLONASS...). The NEO-6M only reports GP, but other modules report
        # several systems, and the total in view is the sum of them.
        self.satellites_in_view_by_system: dict[str, int] = {}

    def update(self, time_budget_seconds: float = 1.2) -> GPSFix:
        """Read NMEA lines for up to time_budget_seconds and return the newest fix.

        The GPS talks once per second, so a budget just over one second
        normally catches a fresh set of sentences.
        """
        stop_time = time.monotonic() + time_budget_seconds
        while time.monotonic() < stop_time:
            raw_line = self.serial_connection.readline()
            if not raw_line:
                continue
            text_line = raw_line.decode("ascii", errors="replace").strip()
            if not text_line.startswith("$"):
                continue  # half a sentence right after opening the port - ignore it
            try:
                sentence = pynmea2.parse(text_line)
            except pynmea2.ParseError:
                continue  # corrupted line (checksum failed) - wait for the next one
            self.sentences_received += 1
            self._apply_sentence(sentence)
        return self.latest_fix

    def _apply_sentence(self, sentence) -> None:
        sentence_type = getattr(sentence, "sentence_type", "")
        if sentence_type == "GGA":
            # gps_qual 0 means "no fix"; anything above 0 means a usable position.
            fix_quality = int(sentence.gps_qual or 0)
            if fix_quality > 0:
                self.latest_fix.has_fix = True
                self.latest_fix.latitude_in_degrees = round(sentence.latitude, 6)
                self.latest_fix.longitude_in_degrees = round(sentence.longitude, 6)
                self.latest_fix.altitude_in_metres = float(sentence.altitude) if sentence.altitude else None
            else:
                self.latest_fix.has_fix = False
            self.latest_fix.satellites_in_use = parse_whole_number_or_none(sentence.num_sats)
            self.latest_fix.horizontal_dilution_of_precision = parse_decimal_number_or_none(sentence.horizontal_dil)
            # strftime gives a clean "12:35:19" (str() would add "+00:00", because pynmea2 marks it as UTC).
            self.latest_fix.utc_time_text = sentence.timestamp.strftime("%H:%M:%S") if sentence.timestamp else None
        elif sentence_type == "GSV":
            # A full satellite list can need several $GPGSV lines (4 satellites per line),
            # but every line repeats the total "in view" count, so any one line is enough.
            satellites_in_view = parse_whole_number_or_none(sentence.num_sv_in_view)
            if satellites_in_view is not None:
                self.satellites_in_view_by_system[sentence.talker] = satellites_in_view
                self.latest_fix.satellites_in_view = sum(self.satellites_in_view_by_system.values())
        elif sentence_type == "RMC":
            # Status "A" = active (valid), "V" = void (no fix).
            if sentence.status == "A" and sentence.spd_over_grnd is not None:
                self.latest_fix.speed_in_kilometres_per_hour = (
                    float(sentence.spd_over_grnd) * self.KNOTS_TO_KILOMETRES_PER_HOUR
                )
            elif sentence.status == "V":
                self.latest_fix.has_fix = False

    def close(self) -> None:
        self.serial_connection.close()
