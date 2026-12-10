"""Pi side of the Uno's timed valve: send DOSE / STOP / HEARTBEAT and read the replies.

The Uno sketch (arduino_uno/water_sensor_bridge) does the safety work itself:
the valve is closed at power-on, a dose longer than MAXIMUM_VALVE_SECONDS is refused,
and the valve closes if no HEARTBEAT arrives for HEARTBEAT_TIMEOUT_SECONDS.
This module only asks; the Uno has the final say, and every answer is returned as-is.

The backend uses it through app/valve.py (UnoValveDriver) when SAJAG_VALVE=uno:
approve() in app/main.py sends DOSE, a background thread sends HEARTBEAT.
No pump is wired: the Uno's built-in LED on pin 13 stands in for the valve.

Example (on the Pi, with the Uno plugged in):
    uno_bridge = UnoSerialBridge()
    valve_controller = UnoValveController(uno_bridge)
    print(valve_controller.start_dose(5))        # {"reply":"DOSE","result":"accepted","seconds":5,...}
    print(valve_controller.send_heartbeat())     # repeat at least every HEARTBEAT_TIMEOUT_SECONDS
    print(valve_controller.stop_valve())         # {"reply":"STOP","result":"closed",...}
"""

from __future__ import annotations

import time
from collections import deque

from sensors.uno_serial_bridge import UnoSerialBridge

# Copies of the sketch's limits, checked against the .ino by a unit test so they cannot drift.
# 5728 s = 350 L KVK cap / (55 drippers x 4 L/h) rounded up; see the sketch for the working.
MAXIMUM_VALVE_SECONDS = 5728
HEARTBEAT_TIMEOUT_SECONDS = 10
# Water readings kept between take_sensor_messages() calls. The Uno sends one a second,
# so this holds about 2 minutes; older ones are dropped rather than filling the memory.
MAXIMUM_SENSOR_MESSAGES_KEPT = 120


class UnoNoReplyError(TimeoutError):
    """The Uno did not answer a command in time (unplugged, wrong sketch, or still booting)."""


class UnoValveController:
    def __init__(self, uno_bridge: UnoSerialBridge, reply_timeout_seconds: float = 2.0) -> None:
        self.uno_bridge = uno_bridge
        self.reply_timeout_seconds = reply_timeout_seconds
        # "valve closed" event lines seen so far ("dose complete" or "heartbeat lost"),
        # kept even when they arrive while we are waiting for some other reply.
        self.valve_events: list[dict] = []
        # Water readings that arrived while we were reading for something else. Without
        # this they would be thrown away, and the backend could not save them.
        self.sensor_messages: deque[dict] = deque(maxlen=MAXIMUM_SENSOR_MESSAGES_KEPT)

    def start_dose(self, valve_seconds: int) -> dict:
        """Ask the Uno to open the valve for valve_seconds, then close it by itself.

        Out-of-range values are refused here before anything is sent; the Uno checks
        again anyway, because it must stay safe even if this code has a bug.
        """
        # bool is a kind of int in Python, so True would otherwise mean "1 second".
        if isinstance(valve_seconds, bool) or not isinstance(valve_seconds, int):
            raise ValueError(f"valve_seconds must be a whole number of seconds, got {valve_seconds!r}")
        if not 1 <= valve_seconds <= MAXIMUM_VALVE_SECONDS:
            raise ValueError(
                f"valve_seconds must be between 1 and {MAXIMUM_VALVE_SECONDS}, got {valve_seconds}"
            )
        return self._send_and_wait_for_reply(f"DOSE {valve_seconds}", "DOSE")

    def stop_valve(self) -> dict:
        """Close the valve now. Safe to send even when it is already closed."""
        return self._send_and_wait_for_reply("STOP", "STOP")

    def send_heartbeat(self) -> dict:
        """Tell the Uno the Pi is still alive; the reply says whether the valve is open."""
        return self._send_and_wait_for_reply("HEARTBEAT", "HEARTBEAT")

    def check_for_valve_events(self) -> list[dict]:
        """Read whatever lines are waiting and return only new "valve closed" events.

        Call this between heartbeats to notice that a dose finished or that the Uno
        closed the valve because heartbeats stopped arriving.
        """
        new_events: list[dict] = []
        for message in self.uno_bridge.read_all_waiting():
            if self._remember_if_valve_event(message):
                new_events.append(message)
            else:
                self._remember_if_sensor_reading(message)
        return new_events

    def take_sensor_messages(self) -> list[dict]:
        """Return the sensor readings (e.g. water) seen since the last call, oldest first."""
        sensor_messages = list(self.sensor_messages)
        self.sensor_messages.clear()
        return sensor_messages

    def _remember_if_valve_event(self, message: dict) -> bool:
        if message.get("event") == "valve closed":
            self.valve_events.append(message)
            return True
        return False

    def _remember_if_sensor_reading(self, message: dict) -> None:
        if message.get("sensor"):
            self.sensor_messages.append(message)

    def _send_and_wait_for_reply(self, command_text: str, expected_reply_name: str) -> dict:
        self.uno_bridge.send_command(command_text)
        # Water readings keep arriving once a second, so skip lines until our reply shows up.
        stop_time = time.monotonic() + self.reply_timeout_seconds
        while time.monotonic() < stop_time:
            message = self.uno_bridge.read_one_message()
            if message is None:
                continue
            if self._remember_if_valve_event(message):
                continue
            self._remember_if_sensor_reading(message)
            # "UNKNOWN" is the sketch's answer when it could not understand the line at all.
            if message.get("reply") in (expected_reply_name, "UNKNOWN"):
                return message
        raise UnoNoReplyError(
            f"No reply from the Uno to {command_text!r} within {self.reply_timeout_seconds} s. "
            "Is water_sensor_bridge (with valve commands) uploaded and the cable plugged in?"
        )
