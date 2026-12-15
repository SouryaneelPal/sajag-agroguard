"""Reads JSON lines sent by the Arduino Uno over USB (see arduino_uno/water_sensor_bridge).

Wiring:
    Arduino Uno USB-B port -> any Raspberry Pi USB port, 115200 baud.
    Our clone Uno (CH340 USB chip) appears as /dev/serial/by-id/usb-1a86_USB2.0-Ser_-if00-port0
    (also reachable as /dev/ttyUSB0). A genuine Uno would appear as /dev/ttyACM0.
    Water sensor S -> Uno A0, + -> Uno 5V, - -> Uno GND (handled by the Uno sketch).

Expected line format, one per second:
    {"device":"uno","sensor":"water","raw_value":512,"voltage":2.50,"uptime_ms":12000,"valve":"closed"}

The same sketch also takes valve commands (DOSE / STOP / HEARTBEAT); send_command() writes
them, and sensors/uno_valve_control.py turns them into safe, checked calls.

Opening the port resets the Uno (the DTR line). For a second or two its bootloader runs,
and a command sent then is lost or arrives cut in half, so the sketch answers
"unknown command" (seen on 11 Dec 2026 after a backend restart). So send_command() first
waits until the sketch has sent one valid JSON line, which proves it is running.
"""

from __future__ import annotations

import json
import logging
import time

from sensors.common import SensorNotFoundError

try:
    import serial
except ImportError:
    serial = None


logger = logging.getLogger(__name__)


class UnoNotReadyError(TimeoutError):
    """The Uno sent no valid JSON line in time after the port was opened, so no command is sent."""


class UnoSerialBridge:
    # After the reset the bootloader runs for about 1-2 s, then the sketch sends a "started"
    # line and a water reading every second. 10 s is far more than a healthy Uno needs.
    SKETCH_START_TIMEOUT_SECONDS = 10.0

    def __init__(self, serial_port: str = "/dev/serial/by-id/usb-1a86_USB2.0-Ser_-if00-port0", baud_rate: int = 115200,
                 read_timeout_seconds: float = 2.0) -> None:
        if serial is None:
            raise SensorNotFoundError("pyserial is not installed. Run setup_pi.sh and activate the venv.")
        try:
            # exclusive=True: if another program (the backend with SAJAG_VALVE=uno, or
            # data_logger.py) already has the port open, opening it here fails instead of
            # two programs reading each other's replies. It works on Linux and macOS.
            self.serial_connection = serial.Serial(serial_port, baud_rate, timeout=read_timeout_seconds,
                                                   exclusive=True)
        except serial.SerialException as serial_error:
            raise SensorNotFoundError(
                f"Arduino Uno not found on {serial_port}, or another program already has it open. "
                "Is the USB cable plugged in? Check with: ls /dev/serial/by-id/ and ls /dev/ttyUSB*. "
                "Only one program may use it: the backend (SAJAG_VALVE=uno) or data_logger.py."
            ) from serial_error
        # Throw away anything left from before the reset, so an old line cannot look like
        # a sign that the sketch is already running.
        self.serial_connection.reset_input_buffer()
        self.port_opened_at = time.monotonic()
        # Becomes True at the first valid JSON line from the sketch; no command is sent before.
        self.sketch_is_running = False
        # Latest message per sensor name, e.g. {"water": {...}}
        self.latest_readings: dict[str, dict] = {}
        self.bad_lines_skipped = 0

    def read_one_message(self) -> dict | None:
        """Read one line and return it as a dictionary, or None if nothing valid arrived."""
        raw_line = self.serial_connection.readline()
        if not raw_line:
            return None
        text_line = raw_line.decode("utf-8", errors="replace").strip()
        try:
            message = json.loads(text_line)
        except json.JSONDecodeError:
            # A partly received line is normal right after connecting; just skip it.
            self._skip_bad_line(text_line)
            return None
        if not isinstance(message, dict):
            self._skip_bad_line(text_line)
            return None
        if not self.sketch_is_running and message.get("device") == "uno":
            self.sketch_is_running = True
            seconds_since_opening = time.monotonic() - self.port_opened_at
            if message.get("status") == "started":
                logger.info("Uno: the sketch has started (%.1f s after the port was opened); "
                            "commands can be sent now.", seconds_since_opening)
            else:
                logger.info("Uno: the sketch is running (first reading %.1f s after the port was opened); "
                            "commands can be sent now.", seconds_since_opening)
        sensor_name = message.get("sensor")
        if sensor_name:
            self.latest_readings[sensor_name] = message
        return message

    def _skip_bad_line(self, text_line: str) -> None:
        """Count a line that is not a JSON object. Before the sketch runs this is normal boot
        noise; after that it means bytes were lost or damaged on the cable, so it is logged."""
        self.bad_lines_skipped += 1
        if self.sketch_is_running:
            logger.warning("Uno: skipped a damaged line (not valid JSON, %d so far): %r",
                           self.bad_lines_skipped, text_line[:120])

    def wait_until_sketch_is_running(self, timeout_seconds: float | None = None) -> None:
        """Read lines until the sketch sends valid JSON. Raises UnoNotReadyError on timeout.

        Lines read here are handled like any other (readings are stored), so nothing is lost
        that read_one_message() would have kept.
        """
        if self.sketch_is_running:
            return
        if timeout_seconds is None:
            timeout_seconds = self.SKETCH_START_TIMEOUT_SECONDS
        logger.info("Uno: waiting up to %.0f s for the sketch to start before sending a command.", timeout_seconds)
        stop_time = time.monotonic() + timeout_seconds
        while time.monotonic() < stop_time and not self.sketch_is_running:
            self.read_one_message()
        if not self.sketch_is_running:
            logger.warning("Uno: no valid line from the sketch within %.0f s, so no command was sent.",
                           timeout_seconds)
            raise UnoNotReadyError(
                f"The Uno sent nothing valid within {timeout_seconds:.0f} s of opening its port, so no "
                "command was sent. Is water_sensor_bridge uploaded and the USB cable plugged in?"
            )

    def update(self, time_budget_seconds: float = 1.2) -> dict[str, dict]:
        """Read every line that arrives within the time budget; return the latest per sensor."""
        stop_time = time.monotonic() + time_budget_seconds
        while time.monotonic() < stop_time:
            self.read_one_message()
        return self.latest_readings

    def read_all_waiting(self) -> list[dict]:
        """Read every complete line already waiting in the buffer, without waiting for new ones.

        Used by data_logger.py, which only visits the Uno every few seconds.
        Returns only the messages received during this call, so a missing
        reading shows up as a blank instead of an old value being repeated.
        """
        messages_received: list[dict] = []
        while self.serial_connection.in_waiting > 0:
            message = self.read_one_message()
            if message is not None:
                messages_received.append(message)
        return messages_received

    def send_command(self, command_text: str) -> None:
        """Send one text command line to the Uno, for example "HEARTBEAT".

        The sketch reads until a newline, so one is added here. Only plain ASCII is
        allowed: the Uno compares bytes, and anything else could never match a command.
        """
        if not command_text.isascii() or "\n" in command_text or "\r" in command_text:
            raise ValueError(f"Uno commands must be one line of plain ASCII, got {command_text!r}")
        # Never send while the Uno may still be in its bootloader after the reset.
        self.wait_until_sketch_is_running()
        self.serial_connection.write((command_text + "\n").encode("ascii"))
        self.serial_connection.flush()  # push it out now instead of waiting in the OS buffer

    def close(self) -> None:
        self.serial_connection.close()
