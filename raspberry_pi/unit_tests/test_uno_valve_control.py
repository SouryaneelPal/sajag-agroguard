"""Uno valve commands (DOSE / STOP / HEARTBEAT) against a fake serial port playing the Uno."""

import re
from pathlib import Path

import pytest

from fake_hardware import FakeSerialPort
from sensors import uno_serial_bridge, uno_valve_control
from sensors.uno_serial_bridge import UnoSerialBridge
from sensors.uno_valve_control import UnoNoReplyError, UnoValveController

SKETCH_PATH = (
    Path(__file__).resolve().parents[2] / "arduino_uno" / "water_sensor_bridge" / "water_sensor_bridge.ino"
)

WATER_LINE = b'{"device":"uno","sensor":"water","raw_value":0,"voltage":0.00,"uptime_ms":1000,"valve":"open"}\r\n'
DOSE_ACCEPTED_LINE = b'{"device":"uno","reply":"DOSE","result":"accepted","seconds":60}\r\n'
DOSE_ALREADY_RUNNING_LINE = (
    b'{"device":"uno","reply":"DOSE","result":"refused","reason":"dose already running, send STOP first"}\r\n'
)
DOSE_OVER_MAXIMUM_LINE = (
    b'{"device":"uno","reply":"DOSE","result":"refused","reason":"over maximum","maximum_seconds":5728}\r\n'
)
STOP_CLOSED_LINE = b'{"device":"uno","reply":"STOP","result":"closed","reason":"stop command"}\r\n'
HEARTBEAT_OPEN_LINE = b'{"device":"uno","reply":"HEARTBEAT","result":"accepted","valve":"open"}\r\n'
UNKNOWN_COMMAND_LINE = b'{"device":"uno","reply":"UNKNOWN","result":"refused","reason":"unknown command"}\r\n'
HEARTBEAT_LOST_LINE = b'{"device":"uno","event":"valve closed","reason":"heartbeat lost","open_ms":10003}\r\n'
DOSE_COMPLETE_LINE = b'{"device":"uno","event":"valve closed","reason":"dose complete","open_ms":60000}\r\n'


def make_valve_controller(
    monkeypatch: pytest.MonkeyPatch,
    replies_by_command: dict[str, list[bytes]],
    lines_already_waiting: list[bytes] | None = None,
) -> tuple[UnoValveController, FakeSerialPort]:
    fake_port = FakeSerialPort(lines_already_waiting or [], replies_by_command)
    monkeypatch.setattr(uno_serial_bridge.serial, "Serial", lambda *args, **kwargs: fake_port)
    monkeypatch.setattr(UnoSerialBridge, "UNO_RESET_WAIT_SECONDS", 0)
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
