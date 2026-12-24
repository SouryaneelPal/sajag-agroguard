"""Uno valve commands (DOSE / STOP / HEARTBEAT) against a fake serial port playing the Uno."""

import re
from pathlib import Path

import pytest

from fake_hardware import FakeSerialPort, FakeUnoMissingFirstCommands
from sensors import uno_serial_bridge, uno_valve_control
from sensors.uno_serial_bridge import UnoNotReadyError, UnoSerialBridge
from sensors.uno_valve_control import UnoNoReplyError, UnoValveController

SKETCH_PATH = (
    Path(__file__).resolve().parents[2] / "arduino_uno" / "water_sensor_bridge" / "water_sensor_bridge.ino"
)

STARTED_LINE = b'{"device":"uno","status":"started","sketch":"water_sensor_bridge","valve":"closed"}\r\n'
WATER_LINE = b'{"device":"uno","sensor":"water","raw_value":0,"voltage":0.00,"uptime_ms":1000,"valve":"open"}\r\n'
DOSE_ACCEPTED_LINE = b'{"device":"uno","reply":"DOSE","result":"accepted","seconds":60}\r\n'
DOSE_ALREADY_RUNNING_LINE = (
    b'{"device":"uno","reply":"DOSE","result":"refused","reason":"dose already running, send STOP first"}\r\n'
)
DOSE_OVER_MAXIMUM_LINE = (
    b'{"device":"uno","reply":"DOSE","result":"refused","reason":"over maximum","maximum_seconds":5728}\r\n'
)
STOP_CLOSED_LINE = b'{"device":"uno","reply":"STOP","result":"closed","reason":"stop command"}\r\n'
STOP_ALREADY_CLOSED_LINE = (
    b'{"device":"uno","reply":"STOP","result":"closed","reason":"stop command, valve was already closed"}\r\n'
)
HEARTBEAT_OPEN_LINE = b'{"device":"uno","reply":"HEARTBEAT","result":"accepted","valve":"open"}\r\n'
UNKNOWN_COMMAND_LINE = b'{"device":"uno","reply":"UNKNOWN","result":"refused","reason":"unknown command"}\r\n'
HEARTBEAT_LOST_LINE = b'{"device":"uno","event":"valve closed","reason":"heartbeat lost","open_ms":10003}\r\n'
DOSE_COMPLETE_LINE = b'{"device":"uno","event":"valve closed","reason":"dose complete","open_ms":60000}\r\n'


def make_valve_controller(
    monkeypatch: pytest.MonkeyPatch,
    replies_by_command: dict[str, list[bytes]],
    lines_already_waiting: list[bytes] | None = None,
) -> tuple[UnoValveController, FakeSerialPort]:
    # The "started" line first: the sketch is running, so commands may be sent at once.
    fake_port = FakeSerialPort([STARTED_LINE, *(lines_already_waiting or [])], replies_by_command)
    monkeypatch.setattr(uno_serial_bridge.serial, "Serial", lambda *args, **kwargs: fake_port)
    # A short timeout keeps the "no reply" test fast; the fake answers instantly anyway.
    return UnoValveController(UnoSerialBridge("/dev/fake-uno"), reply_timeout_seconds=0.05), fake_port


def test_dose_is_sent_as_one_text_line_and_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    valve_controller, fake_port = make_valve_controller(monkeypatch, {"DOSE 60": [WATER_LINE, DOSE_ACCEPTED_LINE]})

    reply = valve_controller.start_dose(60)

    assert fake_port.written_bytes == [b"DOSE 60\n"]
    assert reply["result"] == "accepted" and reply["seconds"] == 60  # the water reading in between is skipped


def test_dose_too_long_is_refused_before_anything_is_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    valve_controller, fake_port = make_valve_controller(monkeypatch, {})

    with pytest.raises(ValueError, match="between 1 and 5728"):
        valve_controller.start_dose(uno_valve_control.MAXIMUM_VALVE_SECONDS + 1)

    assert fake_port.written_bytes == []


@pytest.mark.parametrize("bad_valve_seconds", [0, -5, 2.5, True, "60"])
def test_dose_that_is_not_a_positive_whole_number_is_refused(
    monkeypatch: pytest.MonkeyPatch, bad_valve_seconds: object
) -> None:
    valve_controller, fake_port = make_valve_controller(monkeypatch, {})
    with pytest.raises(ValueError):
        valve_controller.start_dose(bad_valve_seconds)  # type: ignore[arg-type]
    assert fake_port.written_bytes == []


def test_uno_refusal_for_too_long_is_returned_not_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    # If the two limits ever disagree, the Uno's own "over maximum" answer must reach the caller.
    monkeypatch.setattr(uno_valve_control, "MAXIMUM_VALVE_SECONDS", 99999)
    valve_controller, _ = make_valve_controller(monkeypatch, {"DOSE 6000": [DOSE_OVER_MAXIMUM_LINE]})

    reply = valve_controller.start_dose(6000)

    assert reply["result"] == "refused" and reply["reason"] == "over maximum"
    assert reply["maximum_seconds"] == 5728


def test_second_dose_while_running_is_refused_by_the_uno(monkeypatch: pytest.MonkeyPatch) -> None:
    valve_controller, _ = make_valve_controller(monkeypatch, {"DOSE 30": [DOSE_ALREADY_RUNNING_LINE]})
    reply = valve_controller.start_dose(30)
    assert reply["result"] == "refused" and "already running" in reply["reason"]


def test_stop_closes_the_valve(monkeypatch: pytest.MonkeyPatch) -> None:
    valve_controller, fake_port = make_valve_controller(monkeypatch, {"STOP": [STOP_CLOSED_LINE]})
    reply = valve_controller.stop_valve()
    assert fake_port.written_bytes == [b"STOP\n"]
    assert reply["result"] == "closed"


def test_heartbeat_reply_reports_valve_state(monkeypatch: pytest.MonkeyPatch) -> None:
    valve_controller, fake_port = make_valve_controller(monkeypatch, {"HEARTBEAT": [HEARTBEAT_OPEN_LINE]})
    reply = valve_controller.send_heartbeat()
    assert fake_port.written_bytes == [b"HEARTBEAT\n"]
    assert reply["result"] == "accepted" and reply["valve"] == "open"


def test_heartbeat_lost_event_is_reported_as_valve_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    # The Pi went quiet for too long, so the Uno closed the valve on its own and said why.
    valve_controller, _ = make_valve_controller(monkeypatch, {}, [WATER_LINE, HEARTBEAT_LOST_LINE])

    new_events = valve_controller.check_for_valve_events()

    assert [event["reason"] for event in new_events] == ["heartbeat lost"]
    assert valve_controller.valve_events == new_events
    assert valve_controller.check_for_valve_events() == []  # each event is reported once


def test_event_arriving_while_waiting_for_a_reply_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    # The dose ends just as the Pi sends a heartbeat: the event comes first, then the reply.
    closed_heartbeat_line = b'{"device":"uno","reply":"HEARTBEAT","result":"accepted","valve":"closed"}\r\n'
    valve_controller, _ = make_valve_controller(
        monkeypatch, {"HEARTBEAT": [DOSE_COMPLETE_LINE, closed_heartbeat_line]}
    )

    reply = valve_controller.send_heartbeat()

    assert reply["valve"] == "closed"
    assert [event["reason"] for event in valve_controller.valve_events] == ["dose complete"]


def test_water_readings_passed_over_are_kept_for_the_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    # One reading arrives while waiting for the DOSE reply, one while checking for events.
    valve_controller, fake_port = make_valve_controller(monkeypatch, {"DOSE 60": [WATER_LINE, DOSE_ACCEPTED_LINE]})
    valve_controller.start_dose(60)
    fake_port.lines_still_to_send.append(WATER_LINE)
    valve_controller.check_for_valve_events()

    sensor_messages = valve_controller.take_sensor_messages()

    assert [message["sensor"] for message in sensor_messages] == ["water", "water"]
    assert valve_controller.take_sensor_messages() == []  # each reading is handed over once


def test_unknown_command_reply_is_returned(monkeypatch: pytest.MonkeyPatch) -> None:
    # e.g. an older sketch that only knows readings would answer nothing; a confused one says UNKNOWN.
    valve_controller, _ = make_valve_controller(monkeypatch, {"STOP": [UNKNOWN_COMMAND_LINE]})
    assert valve_controller.stop_valve()["reason"] == "unknown command"


def test_no_reply_raises_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    valve_controller, _ = make_valve_controller(monkeypatch, {"STOP": [WATER_LINE]})
    with pytest.raises(UnoNoReplyError, match="No reply from the Uno"):
        valve_controller.stop_valve()


def test_send_command_refuses_more_than_one_line(monkeypatch: pytest.MonkeyPatch) -> None:
    valve_controller, fake_port = make_valve_controller(monkeypatch, {})
    with pytest.raises(ValueError, match="one line"):
        valve_controller.uno_bridge.send_command("STOP\nDOSE 99")
    assert fake_port.written_bytes == []


def test_python_limits_match_the_uno_sketch() -> None:
    sketch_text = SKETCH_PATH.read_text()
    maximum_in_sketch = re.search(r"MAXIMUM_VALVE_SECONDS = (\d+)UL;", sketch_text)
    timeout_in_sketch = re.search(r"HEARTBEAT_TIMEOUT_SECONDS = (\d+)UL;", sketch_text)
    assert maximum_in_sketch and int(maximum_in_sketch.group(1)) == uno_valve_control.MAXIMUM_VALVE_SECONDS
    assert timeout_in_sketch and int(timeout_in_sketch.group(1)) == uno_valve_control.HEARTBEAT_TIMEOUT_SECONDS


def test_maximum_valve_time_covers_the_350_litre_cap() -> None:
    drip_flow_litres_per_hour = 55 * 4  # 55 drippers x 4 L/h, as in the dose calculation
    seconds_for_350_litres = 350 / drip_flow_litres_per_hour * 3600
    assert seconds_for_350_litres <= uno_valve_control.MAXIMUM_VALVE_SECONDS < seconds_for_350_litres + 1


# ---------------- right after the port is opened (the Uno resets and boots)
def make_controller_on_port(monkeypatch: pytest.MonkeyPatch, fake_port: FakeSerialPort) -> UnoValveController:
    monkeypatch.setattr(uno_serial_bridge.serial, "Serial", lambda *args, **kwargs: fake_port)
    return UnoValveController(UnoSerialBridge("/dev/fake-uno"), reply_timeout_seconds=0.05)


def test_no_command_is_sent_until_the_sketch_has_started(monkeypatch: pytest.MonkeyPatch) -> None:
    # Boot noise first (not JSON), then the sketch's first line: only then may DOSE go out.
    fake_port = FakeSerialPort([b"\x00\xf0garbage\r\n", b"\r\n", STARTED_LINE], {"DOSE 60": [DOSE_ACCEPTED_LINE]})
    valve_controller = make_controller_on_port(monkeypatch, fake_port)
    assert valve_controller.uno_bridge.sketch_is_running is False

    reply = valve_controller.start_dose(60)

    assert valve_controller.uno_bridge.sketch_is_running is True
    assert fake_port.lines_still_to_send == []        # the noise and the started line were read first
    assert fake_port.written_bytes == [b"DOSE 60\n"] and reply["result"] == "accepted"


def test_a_water_reading_also_shows_the_sketch_is_running(monkeypatch: pytest.MonkeyPatch) -> None:
    # If the port was opened without a reset there is no "started" line, but readings still come.
    fake_port = FakeSerialPort([WATER_LINE], {"STOP": [STOP_CLOSED_LINE]})
    valve_controller = make_controller_on_port(monkeypatch, fake_port)

    assert valve_controller.stop_valve()["result"] == "closed"
    assert valve_controller.uno_bridge.latest_readings["water"]["raw_value"] == 0   # the reading is kept


def test_silent_uno_gets_no_command_and_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(UnoSerialBridge, "SKETCH_START_TIMEOUT_SECONDS", 0.05)
    fake_port = FakeSerialPort([b"\xff\xfe not json\r\n"], {"DOSE 60": [DOSE_ACCEPTED_LINE]})
    valve_controller = make_controller_on_port(monkeypatch, fake_port)

    with pytest.raises(UnoNotReadyError, match="no command was sent"):
        valve_controller.start_dose(60)

    assert fake_port.written_bytes == []


def test_unknown_command_on_first_dose_retries_once_after_stop_confirms_closed(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    fake_port = FakeUnoMissingFirstCommands(
        [STARTED_LINE], {"STOP": [STOP_ALREADY_CLOSED_LINE], "DOSE 60": [DOSE_ACCEPTED_LINE]}, commands_garbled=1
    )
    valve_controller = make_controller_on_port(monkeypatch, fake_port)

    with caplog.at_level("INFO"):
        reply = valve_controller.start_dose(60)

    assert fake_port.written_bytes == [b"DOSE 60\n", b"STOP\n", b"DOSE 60\n"]
    assert reply["reply"] == "DOSE" and reply["result"] == "accepted"
    assert "answered \"unknown command\", so the valve was not opened" in caplog.text
    assert "valve confirmed closed" in caplog.text


def test_unknown_command_twice_gives_up_and_never_opens(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1st DOSE garbled, STOP understood (valve closed), 2nd DOSE garbled again: no third try.
    fake_port = FakeUnoMissingFirstCommands(
        [STARTED_LINE], {"STOP": [STOP_ALREADY_CLOSED_LINE], "DOSE 60": [DOSE_ACCEPTED_LINE]}, commands_garbled=1
    )
    fake_port.replies_by_command["DOSE 60"] = [UNKNOWN_COMMAND_LINE]
    valve_controller = make_controller_on_port(monkeypatch, fake_port)

    reply = valve_controller.start_dose(60)

    assert fake_port.written_bytes == [b"DOSE 60\n", b"STOP\n", b"DOSE 60\n"]
    assert reply["reply"] == "UNKNOWN"


def test_no_retry_when_the_uno_does_not_confirm_the_valve_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    # The STOP is garbled too, so nobody knows the valve state: DOSE must not be sent again.
    fake_port = FakeUnoMissingFirstCommands(
        [STARTED_LINE], {"STOP": [STOP_ALREADY_CLOSED_LINE], "DOSE 60": [DOSE_ACCEPTED_LINE]}, commands_garbled=2
    )
    valve_controller = make_controller_on_port(monkeypatch, fake_port)

    reply = valve_controller.start_dose(60)

    assert fake_port.written_bytes == [b"DOSE 60\n", b"STOP\n"]
    assert reply["reply"] == "UNKNOWN"


def test_no_retry_when_stop_gets_no_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_port = FakeUnoMissingFirstCommands([STARTED_LINE], {"DOSE 60": [DOSE_ACCEPTED_LINE]}, commands_garbled=1)
    valve_controller = make_controller_on_port(monkeypatch, fake_port)

    with pytest.raises(UnoNoReplyError):
        valve_controller.start_dose(60)

    assert fake_port.written_bytes == [b"DOSE 60\n", b"STOP\n"]


# ---------------- damaged lines and half-received commands
PARTIAL_COMMAND_DROPPED_LINE = b'{"device":"uno","event":"partial command dropped","length":2}\r\n'


def test_partial_command_dropped_event_is_counted_and_never_taken_as_a_valve_event(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    valve_controller, _ = make_valve_controller(monkeypatch, {}, [PARTIAL_COMMAND_DROPPED_LINE, WATER_LINE])

    with caplog.at_level("WARNING"):
        new_events = valve_controller.check_for_valve_events()

    assert new_events == [] and valve_controller.valve_events == []
    assert valve_controller.partial_commands_dropped == 1
    assert "threw away a half-received command (2 bytes)" in caplog.text
    assert len(valve_controller.take_sensor_messages()) == 1      # the reading after it is kept


def test_partial_command_dropped_event_is_not_taken_as_the_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    valve_controller, _ = make_valve_controller(
        monkeypatch, {"HEARTBEAT": [PARTIAL_COMMAND_DROPPED_LINE, HEARTBEAT_OPEN_LINE]})

    reply = valve_controller.send_heartbeat()

    assert reply["reply"] == "HEARTBEAT" and valve_controller.partial_commands_dropped == 1


def test_damaged_line_after_start_up_is_logged_but_boot_noise_is_not(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Boot noise first (before the sketch runs), then a reading with one byte missing, as seen on 15 Dec.
    damaged_water_line = b'{"device":"uno","sensor":"water","raw_value:0,"voltage":0.00,"uptime_ms":9000}\r\n'
    fake_port = FakeSerialPort([b"\xf0\x00boot noise\r\n", STARTED_LINE, damaged_water_line, WATER_LINE])
    valve_controller = make_controller_on_port(monkeypatch, fake_port)

    with caplog.at_level("WARNING"):
        valve_controller.uno_bridge.wait_until_sketch_is_running()
        assert "damaged line" not in caplog.text                  # boot noise is expected
        valve_controller.check_for_valve_events()

    assert valve_controller.uno_bridge.bad_lines_skipped == 2
    assert "skipped a damaged line" in caplog.text and "raw_value:0" in caplog.text


def test_sketch_drops_a_half_received_command_after_100_ms() -> None:
    sketch_text = SKETCH_PATH.read_text()
    assert re.search(r"PARTIAL_COMMAND_TIMEOUT_MILLISECONDS = 100UL;", sketch_text)
    reading_function = sketch_text[sketch_text.index("void readCommandsFromPi()"):]
    reading_function = reading_function[:reading_function.index("\n}\n")]
    # Checked first, and every received byte (even "\r") restarts the 100 ms.
    assert reading_function.index("dropStalePartialCommand();") < reading_function.index("Serial.read()")
    assert "lastCommandByteMilliseconds = millis();" in reading_function


def test_sketch_and_config_use_the_same_baud_rate() -> None:
    # Both sides must change together; 115200 lost bytes on our 16 MHz Uno (15 Dec 2026).
    from sensors.common import load_config

    baud_in_sketch = re.search(r"const long SERIAL_BAUD_RATE = (\d+);", SKETCH_PATH.read_text())
    assert baud_in_sketch and int(baud_in_sketch.group(1)) == 57600
    assert load_config()["uno_serial_bridge"]["baud_rate"] == int(baud_in_sketch.group(1))


# ---------------- the relay (HL-52S, active-low inputs) on Uno pin 7
def sketch_function_body(function_signature: str) -> str:
    sketch_text = SKETCH_PATH.read_text()
    function_text = sketch_text[sketch_text.index(function_signature):]
    return function_text[:function_text.index("\n}\n")]


def test_sketch_drives_the_relay_on_pin_7_and_active_low() -> None:
    sketch_text = SKETCH_PATH.read_text()
    assert "const int VALVE_RELAY_PIN = 7;" in sketch_text     # never 13: the bootloader blinks it
    assert "const int RELAY_INPUT_LEVEL_FOR_VALVE_OPEN = LOW;" in sketch_text
    assert "const int RELAY_INPUT_LEVEL_FOR_VALVE_CLOSED = HIGH;" in sketch_text
    # Only setValveOutputs() writes to the relay pin, so the LOW/HIGH logic lives in one place.
    assert sketch_text.count("digitalWrite(VALVE_RELAY_PIN") == 3   # open, closed, and setup()
    output_function = sketch_function_body("void setValveOutputs(bool valveShouldBeOpen)")
    open_part, closed_part = output_function.split("} else {")
    assert "digitalWrite(VALVE_RELAY_PIN, RELAY_INPUT_LEVEL_FOR_VALVE_OPEN);" in open_part
    assert "digitalWrite(VALVE_INDICATOR_LED_PIN, HIGH);" in open_part        # L LED on = open
    assert "digitalWrite(VALVE_RELAY_PIN, RELAY_INPUT_LEVEL_FOR_VALVE_CLOSED);" in closed_part
    assert "digitalWrite(VALVE_INDICATOR_LED_PIN, LOW);" in closed_part


def test_sketch_sets_the_relay_pin_high_before_making_it_an_output() -> None:
    setup_function = sketch_function_body("void setup()")
    high_first = setup_function.index("digitalWrite(VALVE_RELAY_PIN, RELAY_INPUT_LEVEL_FOR_VALVE_CLOSED);")
    assert high_first < setup_function.index("pinMode(VALVE_RELAY_PIN, OUTPUT);")
    assert setup_function.index("closeValve();") < setup_function.index("Serial.begin")


def test_every_safety_path_in_the_sketch_closes_the_valve() -> None:
    assert "setValveOutputs(false);" in sketch_function_body("void closeValve()")
    assert "closeValve();" in sketch_function_body("void handleStopCommand()")
    assert "closeValve();" in sketch_function_body("void closeValveBecauseOfBadCommand(const char *reason)")
    safety_check = sketch_function_body("void checkValveSafety()")
    assert safety_check.count("closeValve();") == 2                       # dose complete, heartbeat lost
    assert 'closeValveBecauseOfBadCommand("unknown command");' in sketch_function_body(
        "void handleCommand(const char *commandText)")
    assert 'closeValveBecauseOfBadCommand("partial command dropped");' in sketch_function_body(
        "void dropStalePartialCommand()")
    assert 'closeValveBecauseOfBadCommand("command too long");' in sketch_function_body(
        "void readCommandsFromPi()")
