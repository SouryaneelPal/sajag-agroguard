"""u-blox NEO-6M GPS (GY-GPS6MV2 board) driver.

Wiring (GPS board -> Raspberry Pi 4, physical pin numbers):
    VCC -> pin 2 or 4 (5 V)   the GY-GPS6MV2 has its own 3.3 V regulator
    GND -> pin 6 (GND)
    TX  -> pin 10 (GPIO15, Pi RXD)   GPS transmits, Pi receives
    RX  -> pin 8  (GPIO14, Pi TXD)   optional; only needed to send config commands
The GPS TX line idles at 3.3 V on this board, so it is safe for the Pi's RX pin.

Serial: /dev/serial0 at 9600 baud (the module's factory default).
The module sends NMEA text sentences such as $GPGGA and $GPRMC once per second.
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
    number_of_satellites: int | None = None
    speed_in_kilometres_per_hour: float | None = None
    utc_time_text: str | None = None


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
            self.latest_fix.number_of_satellites = int(sentence.num_sats or 0)
            self.latest_fix.utc_time_text = str(sentence.timestamp) if sentence.timestamp else None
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
