"""Arduino Uno bridge fed with fake JSON lines (no Uno needed)."""

import pytest
import serial

from fake_hardware import FakeSerialPort
from sensors import uno_serial_bridge
from sensors.common import SensorNotFoundError
from sensors.uno_serial_bridge import UnoSerialBridge

STARTED_LINE = b'{"device":"uno","status":"started","sketch":"water_sensor_bridge"}\r\n'
WATER_LINE_1 = b'{"device":"uno","sensor":"water","raw_value":120,"voltage":0.59,"uptime_ms":1000}\r\n'
WATER_LINE_2 = b'{"device":"uno","sensor":"water","raw_value":640,"voltage":3.13,"uptime_ms":2000}\r\n'


def make_bridge(monkeypatch: pytest.MonkeyPatch, lines: list[bytes]) -> UnoSerialBridge:
    fake_port = FakeSerialPort(lines)
    monkeypatch.setattr(uno_serial_bridge.serial, "Serial", lambda *args, **kwargs: fake_port)
    return UnoSerialBridge("/dev/fake-uno")


def test_valid_water_message_is_stored(monkeypatch: pytest.MonkeyPatch) -> None:
    uno_bridge = make_bridge(monkeypatch, [WATER_LINE_1])
    message = uno_bridge.read_one_message()
    assert message is not None and message["raw_value"] == 120
    assert uno_bridge.latest_readings["water"]["voltage"] == 0.59


def test_bad_lines_are_counted_and_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    uno_bridge = make_bridge(monkeypatch, [b'{"sensor":"wat\r\n', b"[1, 2, 3]\r\n", b"\r\n", WATER_LINE_1])
    results = [uno_bridge.read_one_message() for _ in range(4)]
    assert results[:3] == [None, None, None]
    assert results[3] is not None
    assert uno_bridge.bad_lines_skipped == 3


def test_timeout_with_no_data_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    assert make_bridge(monkeypatch, []).read_one_message() is None


def test_read_all_waiting_returns_only_this_calls_messages(monkeypatch: pytest.MonkeyPatch) -> None:
    uno_bridge = make_bridge(monkeypatch, [STARTED_LINE, WATER_LINE_1, WATER_LINE_2])

    first_batch = uno_bridge.read_all_waiting()
    second_batch = uno_bridge.read_all_waiting()

    assert [message.get("raw_value") for message in first_batch] == [None, 120, 640]
    assert second_batch == []  # nothing new arrived, so nothing old is repeated


def test_unplugged_uno_gives_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def port_that_does_not_exist(*args, **kwargs):
        raise serial.SerialException("could not open port")

    monkeypatch.setattr(uno_serial_bridge.serial, "Serial", port_that_does_not_exist)
    with pytest.raises(SensorNotFoundError, match="Arduino Uno not found"):
        UnoSerialBridge("/dev/ttyACM0")
