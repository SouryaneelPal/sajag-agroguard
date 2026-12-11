"""The valve: which driver opens it, and the service that runs one dose at a time.

Two drivers share one small interface (ValveDriver):
    MockValveDriver  - default. No hardware; pretends to be the Uno sketch, so CI and
                       laptops can run the whole approve -> valve -> close flow.
    UnoValveDriver   - the real Arduino Uno (sensors/uno_valve_control.py). Its built-in
                       LED on pin 13 stands in for the valve; no pump is wired yet.
Choose with the environment variable SAJAG_VALVE=mock|uno (default mock).

ValveService sits on top of a driver:
    - start_dose() opens the valve and only counts it as open after the driver says
      "accepted";
    - a background thread sends HEARTBEAT every few seconds while a dose runs, and
      watches for "valve closed" events ("dose complete" or "heartbeat lost");
    - stop_dose() sends STOP and only reports "closed" after the driver confirms it.
The Uno keeps itself safe even if all of this fails: it closes the valve after
HEARTBEAT_TIMEOUT_SECONDS without a heartbeat, and refuses doses over the maximum.
"""

from __future__ import annotations

import math
import os
import threading
import time
from collections.abc import Callable
from typing import Protocol

from sensors.common import SensorNotFoundError, load_config
from sensors.uno_serial_bridge import UnoSerialBridge
from sensors.uno_valve_control import HEARTBEAT_TIMEOUT_SECONDS, MAXIMUM_VALVE_SECONDS, UnoValveController

# The Uno closes the valve after 10 s without a heartbeat, so 3 s leaves room for two
# heartbeats to go missing (for example a slow reply) before the valve is cut off.
HEARTBEAT_INTERVAL_SECONDS = 3.0
# How often the background thread wakes up to look for events and water readings.
BACKGROUND_LOOP_SECONDS = 1.0
# If the Uno has not answered a heartbeat for this long, its own 10 s cut-off must
# already have closed the valve, so we stop calling the dose "running".
NO_REPLY_GIVE_UP_SECONDS = HEARTBEAT_TIMEOUT_SECONDS + 5
DEFAULT_DEMO_VALVE_SECONDS = 10
# The background loop counts as frozen if it has not finished a pass for this long. A pass
# normally takes well under a second; with the Uno not answering it can wait for a few
# 2-second reply timeouts, so 15 s leaves plenty of room before calling it frozen.
MAXIMUM_LOOP_SILENCE_SECONDS = 15.0
VALVE_DRIVER_NAMES = ("mock", "uno")


class ValveError(RuntimeError):
    """The valve did not do what was asked. The message is shown to the farmer as-is."""


class ValveUnavailableError(ValveError):
    """No valve driver could be opened (for example SAJAG_VALVE=uno but no Uno found)."""


class ValveBusyError(ValveError):
    """A dose is already running on the valve; it must finish or be stopped first."""


class ValveDriver(Protocol):
    """What ValveService needs from a driver. Replies use the Uno sketch's JSON shape."""

    driver_name: str

    def start_dose(self, valve_seconds: int) -> dict: ...
    def stop_valve(self) -> dict: ...
    def send_heartbeat(self) -> dict: ...
    def collect_new_valve_events(self) -> list[dict]: ...
    def collect_sensor_messages(self) -> list[dict]: ...
    def close(self) -> None: ...


def check_valve_seconds(valve_seconds: int) -> None:
    """The same rule as UnoValveController.start_dose, so both drivers refuse the same values."""
    # bool is a kind of int in Python, so True would otherwise mean "1 second".
    if isinstance(valve_seconds, bool) or not isinstance(valve_seconds, int):
        raise ValueError(f"valve_seconds must be a whole number of seconds, got {valve_seconds!r}")
    if not 1 <= valve_seconds <= MAXIMUM_VALVE_SECONDS:
        raise ValueError(f"valve_seconds must be between 1 and {MAXIMUM_VALVE_SECONDS}, got {valve_seconds}")


class MockValveDriver:
    """Behaves like the Uno sketch, in memory, with no hardware.

    It keeps the sketch's rules: one dose at a time, close after the dose time, and close
    if no heartbeat arrives for HEARTBEAT_TIMEOUT_SECONDS. It gives no water readings,
    because there is no sensor to read (readings are never made up).
    clock is time.monotonic normally; tests pass a fake clock they can move forward.
    """

    driver_name = "mock"

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.valve_is_open = False
        self.valve_opened_at = 0.0
        self.valve_open_seconds = 0
        self.last_heartbeat_at = 0.0
        self.commands_received: list[str] = []      # lets tests check what was asked
        self.waiting_valve_events: list[dict] = []

    def start_dose(self, valve_seconds: int) -> dict:
        check_valve_seconds(valve_seconds)
        self._close_if_time_is_up()
        self.commands_received.append(f"DOSE {valve_seconds}")
        if self.valve_is_open:
            return {"device": "mock", "reply": "DOSE", "result": "refused",
                    "reason": "dose already running, send STOP first"}
        self.valve_is_open = True
        self.valve_opened_at = self.last_heartbeat_at = self.clock()
        self.valve_open_seconds = valve_seconds
        return {"device": "mock", "reply": "DOSE", "result": "accepted", "seconds": valve_seconds}

    def stop_valve(self) -> dict:
        self._close_if_time_is_up()
        self.commands_received.append("STOP")
        was_open = self.valve_is_open
        self.valve_is_open = False
        return {"device": "mock", "reply": "STOP", "result": "closed",
                "reason": "stop command" if was_open else "stop command, valve was already closed"}

    def send_heartbeat(self) -> dict:
        self._close_if_time_is_up()
        self.commands_received.append("HEARTBEAT")
        self.last_heartbeat_at = self.clock()
        return {"device": "mock", "reply": "HEARTBEAT", "result": "accepted",
                "valve": "open" if self.valve_is_open else "closed"}

    def collect_new_valve_events(self) -> list[dict]:
        self._close_if_time_is_up()
        new_events, self.waiting_valve_events = self.waiting_valve_events, []
        return new_events

    def collect_sensor_messages(self) -> list[dict]:
        return []

    def close(self) -> None:
        self.valve_is_open = False

    def _close_if_time_is_up(self) -> None:
        """Same order as checkValveSafety() in the sketch: dose time first, then heartbeat."""
        if not self.valve_is_open:
            return
        now = self.clock()
        if now - self.valve_opened_at >= self.valve_open_seconds:
            close_reason = "dose complete"
        elif now - self.last_heartbeat_at >= HEARTBEAT_TIMEOUT_SECONDS:
            close_reason = "heartbeat lost"
        else:
            return
        self.valve_is_open = False
        self.waiting_valve_events.append({"device": "mock", "event": "valve closed", "reason": close_reason,
                                          "open_ms": round((now - self.valve_opened_at) * 1000)})


class UnoValveDriver:
    """The real Uno, through UnoValveController. Every reply is the Uno's own."""

    driver_name = "uno"

    def __init__(self, valve_controller: UnoValveController) -> None:
        self.valve_controller = valve_controller
        # valve_controller.valve_events keeps every event, including ones that arrived
        # while waiting for a reply; this counts how many were already handed on.
        self.number_of_events_handed_on = 0

    def start_dose(self, valve_seconds: int) -> dict:
        return self.valve_controller.start_dose(valve_seconds)

    def stop_valve(self) -> dict:
        return self.valve_controller.stop_valve()

    def send_heartbeat(self) -> dict:
        return self.valve_controller.send_heartbeat()

    def collect_new_valve_events(self) -> list[dict]:
        self.valve_controller.check_for_valve_events()
        new_events = self.valve_controller.valve_events[self.number_of_events_handed_on:]
        self.number_of_events_handed_on = len(self.valve_controller.valve_events)
        return new_events

    def collect_sensor_messages(self) -> list[dict]:
        return self.valve_controller.take_sensor_messages()

    def close(self) -> None:
        self.valve_controller.uno_bridge.close()


def open_uno_valve_driver(uno_config: dict) -> UnoValveDriver:
    """Open the Uno named in config.yaml (uno_serial_bridge). Raises SensorNotFoundError."""
    uno_bridge = UnoSerialBridge(uno_config["serial_port"], uno_config["baud_rate"],
                                 uno_config["read_timeout_seconds"])
    return UnoValveDriver(UnoValveController(uno_bridge))


def valve_driver_name_from_environment() -> str:
    """SAJAG_VALVE, default "mock". Anything else stops the app: a typo must not
    silently give the mock valve when the real one was wanted."""
    driver_name = os.getenv("SAJAG_VALVE", "mock").strip().lower()
    if driver_name not in VALVE_DRIVER_NAMES:
        raise ValueError(f"SAJAG_VALVE must be one of {VALVE_DRIVER_NAMES}, got {driver_name!r}")
    return driver_name


def demo_valve_seconds_from_environment() -> int | None:
    """In demo mode (SAJAG_DEMO_MODE=1) the real valve run is cut to SAJAG_DEMO_VALVE_SECONDS
    (default 10), so a demo does not take 80+ minutes. None when demo mode is off."""
    if os.getenv("SAJAG_DEMO_MODE") != "1":
        return None
    text_value = os.getenv("SAJAG_DEMO_VALVE_SECONDS", str(DEFAULT_DEMO_VALVE_SECONDS))
    try:
        demo_seconds = int(text_value)
    except ValueError:
        demo_seconds = 0
    if not 1 <= demo_seconds <= MAXIMUM_VALVE_SECONDS:
        raise ValueError(f"SAJAG_DEMO_VALVE_SECONDS must be a whole number from 1 to "
                         f"{MAXIMUM_VALVE_SECONDS}, got {text_value!r}")
    return demo_seconds


def plan_valve_run(valve_minutes: float, demo_valve_seconds: int | None) -> dict:
    """How long the valve really runs for a dose, and the note that explains any shortening.

    Rounded UP to whole seconds so the plant never gets less than the approved water."""
    full_valve_seconds = max(1, math.ceil(valve_minutes * 60))
    demo_shortened = demo_valve_seconds is not None and demo_valve_seconds < full_valve_seconds
    valve_seconds = demo_valve_seconds if demo_shortened else full_valve_seconds
    demo_note = (f"demo: valve runs {valve_seconds} s instead of {valve_minutes:.0f} min"
                 if demo_shortened else None)
    return {"seconds": valve_seconds, "full_seconds": full_valve_seconds,
            "demo_shortened": demo_shortened, "demo_note": demo_note}


def describe_driver_error(error: Exception) -> str:
    return str(error) or type(error).__name__


class ValveService:
    """Runs at most one dose at a time on one valve driver, and keeps it alive with heartbeats.

    Locking: valve_lock is held for every conversation with the driver (one serial port,
    one speaker at a time). The callbacks (on_valve_closed, on_sensor_messages) are always
    called AFTER valve_lock is released, because they take the backend's database lock;
    taking the two locks in opposite orders in two threads could freeze both forever.
    """

    def __init__(self, valve_driver: ValveDriver | None, driver_name: str, unavailable_reason: str | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 heartbeat_interval_seconds: float = HEARTBEAT_INTERVAL_SECONDS,
                 background_loop_seconds: float = BACKGROUND_LOOP_SECONDS) -> None:
        self.valve_driver = valve_driver
        self.driver_name = driver_name
        self.unavailable_reason = unavailable_reason
        self.clock = clock
        self.heartbeat_interval_seconds = heartbeat_interval_seconds
        self.background_loop_seconds = background_loop_seconds
        self.valve_lock = threading.Lock()
        # Set by create_app(): on_valve_closed(dose_id, close_reason, stop_was_requested)
        # and on_sensor_messages(list_of_messages).
        self.on_valve_closed: Callable[[int, str, bool], None] | None = None
        self.on_sensor_messages: Callable[[list[dict]], None] | None = None
        self.open_dose_id: int | None = None
        self.valve_opened_at = 0.0
        self.planned_valve_seconds = 0
        self.demo_note: str | None = None
        # After a STOP the Uno did not confirm, heartbeats stop so its own cut-off closes the valve.
        self.stop_was_requested = False
        self.last_heartbeat_sent_at = 0.0
        self.last_heartbeat_reply_at = 0.0
        self.heartbeats_sent = 0
        self.last_close_reason: str | None = None
        self.last_closed_dose_id: int | None = None
        self.last_error: str | None = None
        self.stop_background_thread = threading.Event()
        self.background_thread: threading.Thread | None = None
        # Real time (not self.clock, which tests replace) when the loop last finished a pass.
        self.last_loop_pass_finished_at = time.monotonic()

    @property
    def available(self) -> bool:
        return self.valve_driver is not None

    @property
    def driver_label(self) -> str:
        """How people should read the driver's name: "Uno" or "mock valve"."""
        return "Uno" if self.driver_name == "uno" else f"{self.driver_name} valve"

    # ---------------- doses
    def start_dose(self, dose_id: int, valve_seconds: int, demo_note: str | None = None) -> dict:
        """Open the valve for one dose. Returns the driver's "accepted" reply.

        Raises ValveError (with a message for the farmer) if the valve is unavailable, busy,
        refused the dose or did not answer. Only after "accepted" is the dose counted as open.
        """
        with self.valve_lock:
            if self.valve_driver is None:
                raise ValveUnavailableError(f"valve unavailable: {self.unavailable_reason}")
            if self.open_dose_id is not None:
                raise ValveBusyError(f"dose {self.open_dose_id} is still running on the valve; stop it first")
            try:
                dose_reply = self.valve_driver.start_dose(valve_seconds)
            except ValueError as refused_before_sending:    # e.g. longer than MAXIMUM_VALVE_SECONDS
                self.last_error = f"the valve did not open: {describe_driver_error(refused_before_sending)}"
                raise ValveError(self.last_error) from refused_before_sending
            except OSError as driver_error:                  # includes "no reply" timeouts
                self.last_error = f"the valve did not open: {describe_driver_error(driver_error)}"
                self._send_stop_just_in_case()
                raise ValveError(self.last_error) from driver_error
            if dose_reply.get("reply") == "UNKNOWN":
                self.last_error = (f"the valve did NOT open: the {self.driver_label} did not understand the DOSE "
                                   f"command (it answered {dose_reply.get('reason', 'unknown command')!r}). It may "
                                   "still have been starting up after its port was opened. Wait a few seconds "
                                   "and approve again.")
                raise ValveError(self.last_error)
            if dose_reply.get("result") != "accepted":
                refusal_reason = dose_reply.get("reason", "no reason given")
                self.last_error = f"the {self.driver_label} refused the dose: {refusal_reason}"
                raise ValveError(self.last_error)
            now = self.clock()
            self.open_dose_id = dose_id
            self.valve_opened_at = self.last_heartbeat_sent_at = self.last_heartbeat_reply_at = now
            self.planned_valve_seconds = valve_seconds
            self.demo_note = demo_note
            self.stop_was_requested = False
            self.last_error = None
            return dose_reply

    def stop_dose(self, dose_id: int) -> dict:
        """Close the valve for this dose. Returns the driver's "closed" reply.

        Raises ValveError if the driver does not confirm. Heartbeats stop either way, so
        even an unconfirmed STOP ends with the Uno closing the valve by itself."""
        with self.valve_lock:
            if self.open_dose_id != dose_id:
                raise ValveError(f"dose {dose_id} is not running on the valve")
            self.stop_was_requested = True
            if self.valve_driver is None:       # cannot happen while a dose is open; kept for safety
                raise ValveUnavailableError(f"valve unavailable: {self.unavailable_reason}")
            try:
                stop_reply = self.valve_driver.stop_valve()
            except OSError as driver_error:
                self.last_error = (f"STOP not confirmed: {describe_driver_error(driver_error)}. Heartbeats have "
                                   f"stopped, so the Uno closes the valve by itself within "
                                   f"{HEARTBEAT_TIMEOUT_SECONDS} s. Check the valve by hand.")
                raise ValveError(self.last_error) from driver_error
            if stop_reply.get("result") != "closed":
                self.last_error = (f"STOP not confirmed: the {self.driver_label} answered "
                                   f"{stop_reply.get('reason', stop_reply)!r}. Heartbeats have stopped, so the "
                                   f"Uno closes the valve by itself within {HEARTBEAT_TIMEOUT_SECONDS} s.")
                raise ValveError(self.last_error)
            self._mark_closed("stop command")
            return stop_reply

    def is_running(self, dose_id: int) -> bool:
        with self.valve_lock:
            return self.open_dose_id == dose_id

    # ---------------- background work
    def run_one_cycle(self) -> None:
        """One pass of the background thread: events, heartbeat, water readings.
        Tests call this directly instead of waiting for the thread."""
        closed_doses: list[tuple[int, str, bool]] = []
        sensor_messages: list[dict] = []
        with self.valve_lock:
            if self.valve_driver is None:
                return
            try:
                closed_doses += self._handle_events(self.valve_driver.collect_new_valve_events())
                if self.open_dose_id is not None and not self.stop_was_requested:
                    closed_doses += self._send_heartbeat_if_due()
                if (self.open_dose_id is not None and
                        self.clock() - self.last_heartbeat_reply_at >= NO_REPLY_GIVE_UP_SECONDS):
                    closed_doses.append(self._mark_closed(
                        f"no heartbeat for {NO_REPLY_GIVE_UP_SECONDS} s after an unconfirmed STOP, so the Uno's "
                        f"{HEARTBEAT_TIMEOUT_SECONDS} s cut-off has closed the valve" if self.stop_was_requested
                        else f"no reply from the Uno for {NO_REPLY_GIVE_UP_SECONDS} s (it closes the valve by "
                             f"itself after {HEARTBEAT_TIMEOUT_SECONDS} s without a heartbeat)"))
                sensor_messages = self.valve_driver.collect_sensor_messages()
            except OSError as driver_error:      # e.g. the USB cable was pulled out
                self.last_error = f"talking to the valve failed: {describe_driver_error(driver_error)}"
        self._tell_callbacks(closed_doses, sensor_messages)

    def _send_heartbeat_if_due(self) -> list[tuple[int, str, bool]]:
        now = self.clock()
        if now - self.last_heartbeat_sent_at < self.heartbeat_interval_seconds:
            return []
        self.last_heartbeat_sent_at = now
        try:
            heartbeat_reply = self.valve_driver.send_heartbeat()
        except OSError as driver_error:
            self.last_error = f"no heartbeat reply: {describe_driver_error(driver_error)}"
            return []
        self.heartbeats_sent += 1
        self.last_heartbeat_reply_at = self.clock()
        # An event that arrived while waiting for the reply ("dose complete" just then).
        closed_doses = self._handle_events(self.valve_driver.collect_new_valve_events())
        if self.open_dose_id is not None and heartbeat_reply.get("valve") == "closed":
            # The valve is closed but no event said why (for example the Uno was reset).
            closed_doses.append(self._mark_closed("the Uno reports the valve closed (no close event received)"))
        return closed_doses

    def _handle_events(self, valve_events: list[dict]) -> list[tuple[int, str, bool]]:
        closed_doses = []
        for valve_event in valve_events:
            close_reason = valve_event.get("reason", "unknown")
            if self.open_dose_id is not None:
                closed_doses.append(self._mark_closed(close_reason))
            else:
                self.last_close_reason = close_reason    # e.g. a late event after a confirmed STOP
        return closed_doses

    def _mark_closed(self, close_reason: str) -> tuple[int, str, bool]:
        closed_dose = (self.open_dose_id, close_reason, self.stop_was_requested)
        self.last_closed_dose_id = self.open_dose_id
        self.last_close_reason = close_reason
        self.open_dose_id = None
        self.demo_note = None
        self.stop_was_requested = False
        return closed_dose

    def _send_stop_just_in_case(self) -> None:
        """After a DOSE with no clear answer, the valve might have opened anyway: close it."""
        try:
            self.valve_driver.stop_valve()
        except OSError:
            pass   # the Uno's own heartbeat cut-off still closes it within 10 s

    def _tell_callbacks(self, closed_doses: list[tuple[int, str, bool]], sensor_messages: list[dict]) -> None:
        for dose_id, close_reason, stop_was_requested in closed_doses:
            if self.on_valve_closed is not None:
                self.on_valve_closed(dose_id, close_reason, stop_was_requested)
        if sensor_messages and self.on_sensor_messages is not None:
            self.on_sensor_messages(sensor_messages)

    def _background_loop(self) -> None:
        # wait() returns True as soon as shutdown() sets the event, ending the loop at once.
        while not self.stop_background_thread.wait(self.background_loop_seconds):
            try:
                self.run_one_cycle()
            except Exception as unexpected_error:   # the heartbeat thread must never die quietly
                self.last_error = f"valve background loop error: {describe_driver_error(unexpected_error)}"
            self.last_loop_pass_finished_at = time.monotonic()

    def is_background_loop_healthy(self, maximum_silence_seconds: float = MAXIMUM_LOOP_SILENCE_SECONDS) -> bool:
        """For the systemd watchdog: is the heartbeat loop still running and making progress?

        With no valve driver (mock off, or the Uno unavailable) there is no loop to watch, so
        this says healthy: restarting would not bring a missing Uno back by itself."""
        if self.valve_driver is None:
            return True
        if self.background_thread is None or not self.background_thread.is_alive():
            return False
        return time.monotonic() - self.last_loop_pass_finished_at <= maximum_silence_seconds

    def start_background_thread(self) -> None:
        if self.valve_driver is None or self.background_thread is not None:
            return
        self.stop_background_thread.clear()
        self.last_loop_pass_finished_at = time.monotonic()
        self.background_thread = threading.Thread(target=self._background_loop, name="valve-heartbeat",
                                                  daemon=True)
        self.background_thread.start()

    def shutdown(self) -> None:
        """App is stopping: send STOP FIRST if a dose is running, then stop the thread and
        close the port. If STOP is not confirmed, the Uno's heartbeat cut-off still closes it."""
        closed_doses = []
        with self.valve_lock:
            if self.valve_driver is not None and self.open_dose_id is not None:
                self.stop_was_requested = True
                try:
                    stop_reply = self.valve_driver.stop_valve()
                    stop_confirmed = stop_reply.get("result") == "closed"
                except OSError:
                    stop_confirmed = False
                closed_doses.append(self._mark_closed(
                    "backend shut down (STOP confirmed)" if stop_confirmed
                    else "backend shut down (STOP not confirmed; the Uno closes it after "
                         f"{HEARTBEAT_TIMEOUT_SECONDS} s without a heartbeat)"))
        self.stop_background_thread.set()
        if self.background_thread is not None:
            self.background_thread.join(timeout=5)
            self.background_thread = None
        self._tell_callbacks(closed_doses, [])
        with self.valve_lock:
            if self.valve_driver is not None:
                self.valve_driver.close()

    # ---------------- for GET /api/valve/state
    def describe_state(self) -> dict:
        with self.valve_lock:
            valve_is_open = self.open_dose_id is not None
            seconds_left = (max(0, math.ceil(self.planned_valve_seconds - (self.clock() - self.valve_opened_at)))
                            if valve_is_open else None)
            return {"driver": self.driver_name, "available": self.available,
                    "unavailable_reason": self.unavailable_reason,
                    "valve": "open" if valve_is_open else "closed",
                    "dose_id": self.open_dose_id,
                    "planned_seconds": self.planned_valve_seconds if valve_is_open else None,
                    "seconds_left": seconds_left, "demo_note": self.demo_note if valve_is_open else None,
                    "stop_requested": self.stop_was_requested if valve_is_open else False,
                    "last_closed_dose_id": self.last_closed_dose_id, "last_close_reason": self.last_close_reason,
                    "last_error": self.last_error, "heartbeats_sent": self.heartbeats_sent}


def build_valve_service_from_environment() -> ValveService:
    """SAJAG_VALVE=mock (default) or uno. If "uno" is chosen but the Uno cannot be opened,
    the service starts UNAVAILABLE and says why; it never falls back to the mock valve."""
    driver_name = valve_driver_name_from_environment()
    if driver_name == "mock":
        return ValveService(MockValveDriver(), "mock")
    try:
        uno_driver = open_uno_valve_driver(load_config()["uno_serial_bridge"])
    except SensorNotFoundError as open_error:
        return ValveService(None, "uno", unavailable_reason=f"{open_error} Restart the backend after fixing it.")
    return ValveService(uno_driver, "uno")
