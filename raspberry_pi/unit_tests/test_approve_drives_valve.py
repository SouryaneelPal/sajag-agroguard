"""Approve -> valve -> heartbeat -> close, with a fake serial port playing the Uno (no hardware).

The valve service gets a fake clock, so a test can say "3 seconds later" without waiting,
and calls run_one_cycle() itself instead of waiting for the background thread.
"""

import threading

import pytest
import serial
from fastapi.testclient import TestClient

from app.main import create_app
from app.valve import MockValveDriver, UnoValveDriver, ValveService
from fake_hardware import FakeSerialPort, FakeUnoMissingFirstCommands
from sensors import uno_serial_bridge
from sensors.uno_serial_bridge import UnoSerialBridge
from sensors.uno_valve_control import UnoValveController

# Zone 7 at 20 % moisture gives 300 L. 300 L / (55 drippers x 4 L/h) = 81.8 min = 4909.1 s,
# rounded UP to 4910 s so the plant never gets less than the approved water.
FULL_VALVE_SECONDS_FOR_300_LITRES = 4910

WATER_LINE = b'{"device":"uno","sensor":"water","raw_value":312,"voltage":1.52,"uptime_ms":9000,"valve":"open"}\r\n'
DOSE_ALREADY_RUNNING_LINE = (
    b'{"device":"uno","reply":"DOSE","result":"refused","reason":"dose already running, send STOP first"}\r\n'
)
STOP_CLOSED_LINE = b'{"device":"uno","reply":"STOP","result":"closed","reason":"stop command"}\r\n'
STOP_ALREADY_CLOSED_LINE = (
    b'{"device":"uno","reply":"STOP","result":"closed","reason":"stop command, valve was already closed"}\r\n'
)
HEARTBEAT_OPEN_LINE = b'{"device":"uno","reply":"HEARTBEAT","result":"accepted","valve":"open"}\r\n'
UNO_STARTED_LINE = b'{"device":"uno","status":"started","sketch":"water_sensor_bridge","valve":"closed"}\r\n'
DOSE_COMPLETE_LINE = b'{"device":"uno","event":"valve closed","reason":"dose complete","open_ms":10000}\r\n'
HEARTBEAT_LOST_LINE = b'{"device":"uno","event":"valve closed","reason":"heartbeat lost","open_ms":10003}\r\n'


def dose_accepted_line(valve_seconds: int) -> bytes:
    return f'{{"device":"uno","reply":"DOSE","result":"accepted","seconds":{valve_seconds}}}\r\n'.encode()


class FakeClock:
    """Stands in for time.monotonic; advance() moves time forward instantly."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_app_with_fake_uno(tmp_path, monkeypatch, replies_by_command, lines_already_waiting=None,
                           commands_garbled_after_start=0):
    # The "started" line first: the sketch is running, so commands may be sent at once.
    # commands_garbled_after_start > 0 plays an Uno that answers "unknown command" to its first commands.
    fake_port = FakeUnoMissingFirstCommands([UNO_STARTED_LINE, *(lines_already_waiting or [])], replies_by_command,
                                            commands_garbled=commands_garbled_after_start)
    monkeypatch.setattr(uno_serial_bridge.serial, "Serial", lambda *arguments, **keyword_arguments: fake_port)
    # A short reply timeout keeps the "no reply" tests fast; the fake answers at once anyway.
    valve_controller = UnoValveController(UnoSerialBridge("/dev/fake-uno"), reply_timeout_seconds=0.05)
    fake_clock = FakeClock()
    valve_service = ValveService(UnoValveDriver(valve_controller), "uno", clock=fake_clock)
    client = TestClient(create_app(str(tmp_path / "valve.db"), valve_service=valve_service))
    return client, fake_port, fake_clock


def commands_sent(fake_port: FakeSerialPort) -> list[str]:
    return [written.decode("ascii").strip() for written in fake_port.written_bytes]


def propose_300_litres(client: TestClient) -> int:
    return client.post("/api/dose/propose", json={"zone": 7, "now_pct": 20}).json()["dose_id"]


def approve(client: TestClient, dose_id: int):
    return client.post(f"/api/dose/{dose_id}/approve", json={"who": "farmer"})


def latest_dose_status(client: TestClient) -> str:
    return client.get("/api/state").json()["latest_dose"]["status"]


def audit_actions(client: TestClient) -> list[str]:
    return [audit_row["action"] for audit_row in client.get("/api/audit").json()]


def start_running_dose(tmp_path, monkeypatch, extra_replies=None):
    full_dose_command = f"DOSE {FULL_VALVE_SECONDS_FOR_300_LITRES}"
    replies_by_command = {full_dose_command: [dose_accepted_line(FULL_VALVE_SECONDS_FOR_300_LITRES)],
                          "HEARTBEAT": [HEARTBEAT_OPEN_LINE], **(extra_replies or {})}
    client, fake_port, fake_clock = make_app_with_fake_uno(tmp_path, monkeypatch, replies_by_command)
    dose_id = propose_300_litres(client)
    assert approve(client, dose_id).json()["status"] == "running"
    return client, fake_port, fake_clock, dose_id


# ---------------- approve sends exactly one DOSE with the right seconds
def test_approve_sends_one_dose_command_with_the_full_valve_seconds(tmp_path, monkeypatch):
    client, fake_port, _, dose_id = start_running_dose(tmp_path, monkeypatch)

    assert commands_sent(fake_port) == [f"DOSE {FULL_VALVE_SECONDS_FOR_300_LITRES}"]
    assert latest_dose_status(client) == "running"
    valve_state = client.get("/api/valve/state").json()
    assert valve_state["valve"] == "open" and valve_state["dose_id"] == dose_id
    assert valve_state["seconds_left"] == FULL_VALVE_SECONDS_FOR_300_LITRES and valve_state["demo_note"] is None
    assert valve_state["demo_valve_seconds"] is None                      # demo mode is off
    assert any(action.startswith(f"Valve opened for dose {dose_id} (uno)") for action in audit_actions(client))


@pytest.mark.parametrize(("demo_seconds_setting", "expected_valve_seconds"), [(None, 10), ("7", 7)])
def test_demo_mode_shortens_the_valve_run_and_says_so(tmp_path, monkeypatch, demo_seconds_setting,
                                                      expected_valve_seconds):
    monkeypatch.setenv("SAJAG_DEMO_MODE", "1")
    if demo_seconds_setting is not None:
        monkeypatch.setenv("SAJAG_DEMO_VALVE_SECONDS", demo_seconds_setting)
    client, fake_port, _ = make_app_with_fake_uno(
        tmp_path, monkeypatch, {f"DOSE {expected_valve_seconds}": [dose_accepted_line(expected_valve_seconds)]})

    approval = approve(client, propose_300_litres(client)).json()

    assert commands_sent(fake_port) == [f"DOSE {expected_valve_seconds}"]
    expected_note = f"demo: valve runs {expected_valve_seconds} s instead of 82 min"
    assert approval["valve"]["demo_shortened"] is True and approval["valve"]["demo_note"] == expected_note
    assert approval["valve"]["full_seconds"] == FULL_VALVE_SECONDS_FOR_300_LITRES
    valve_state = client.get("/api/valve/state").json()
    assert valve_state["demo_note"] == expected_note and valve_state["demo_valve_seconds"] == expected_valve_seconds


# ---------------- the Uno refuses or does not answer
def test_uno_refusal_leaves_the_dose_not_running(tmp_path, monkeypatch):
    client, fake_port, _ = make_app_with_fake_uno(
        tmp_path, monkeypatch, {f"DOSE {FULL_VALVE_SECONDS_FOR_300_LITRES}": [DOSE_ALREADY_RUNNING_LINE]})
    dose_id = propose_300_litres(client)

    approval = approve(client, dose_id)

    assert approval.status_code == 502
    assert "did NOT open" in approval.json()["detail"] and "dose already running" in approval.json()["detail"]
    assert latest_dose_status(client) == "valve failed"
    assert client.get("/api/valve/state").json()["valve"] == "closed"
    assert any(action.startswith(f"Valve did NOT open for dose {dose_id}") for action in audit_actions(client))
    assert commands_sent(fake_port) == [f"DOSE {FULL_VALVE_SECONDS_FOR_300_LITRES}"]
    assert client.get("/api/audit/verify").json()["chain_ok"]


def test_no_reply_from_the_uno_leaves_the_dose_not_running(tmp_path, monkeypatch):
    client, fake_port, _ = make_app_with_fake_uno(tmp_path, monkeypatch, {})   # the Uno never answers
    dose_id = propose_300_litres(client)

    approval = approve(client, dose_id)

    assert approval.status_code == 502 and "No reply from the Uno" in approval.json()["detail"]
    assert latest_dose_status(client) == "valve failed"
    assert client.get("/api/valve/state").json()["valve"] == "closed"
    assert any("Valve did NOT open" in action for action in audit_actions(client))
    # Exactly one DOSE; then a STOP just in case the DOSE got through but the reply was lost.
    assert commands_sent(fake_port) == [f"DOSE {FULL_VALVE_SECONDS_FOR_300_LITRES}", "STOP"]


def test_unknown_command_right_after_start_up_is_retried_once_after_a_confirmed_stop(tmp_path, monkeypatch):
    # 11 Dec: just after the backend opened the port, the Uno answered the first DOSE "unknown command".
    full_dose = f"DOSE {FULL_VALVE_SECONDS_FOR_300_LITRES}"
    client, fake_port, _ = make_app_with_fake_uno(
        tmp_path, monkeypatch, {full_dose: [dose_accepted_line(FULL_VALVE_SECONDS_FOR_300_LITRES)],
                                "STOP": [STOP_ALREADY_CLOSED_LINE]}, commands_garbled_after_start=1)

    approval = approve(client, propose_300_litres(client))

    assert approval.status_code == 200 and approval.json()["status"] == "running"
    assert commands_sent(fake_port) == [full_dose, "STOP", full_dose]
    assert client.get("/api/valve/state").json()["valve"] == "open"


def test_unknown_command_that_does_not_go_away_is_a_clear_error_and_nothing_opens(tmp_path, monkeypatch):
    # The STOP is garbled too, so the valve state is not confirmed: no second DOSE is sent.
    full_dose = f"DOSE {FULL_VALVE_SECONDS_FOR_300_LITRES}"
    client, fake_port, _ = make_app_with_fake_uno(
        tmp_path, monkeypatch, {full_dose: [dose_accepted_line(FULL_VALVE_SECONDS_FOR_300_LITRES)],
                                "STOP": [STOP_ALREADY_CLOSED_LINE]}, commands_garbled_after_start=2)
    dose_id = propose_300_litres(client)

    approval = approve(client, dose_id)

    assert approval.status_code == 502
    detail = approval.json()["detail"]
    assert "valve did NOT open" in detail and "did not understand the DOSE command" in detail
    assert commands_sent(fake_port) == [full_dose, "STOP"]
    assert latest_dose_status(client) == "valve failed"
    valve_state = client.get("/api/valve/state").json()
    assert valve_state["valve"] == "closed" and "did not understand" in valve_state["last_error"]
    assert any(action.startswith(f"Valve did NOT open for dose {dose_id}") for action in audit_actions(client))


def test_second_dose_is_refused_while_one_is_running(tmp_path, monkeypatch):
    client, fake_port, _, _ = start_running_dose(tmp_path, monkeypatch)
    second_dose_id = propose_300_litres(client)

    assert approve(client, second_dose_id).status_code == 409
    assert latest_dose_status(client) == "proposed"           # still approvable later
    assert len(commands_sent(fake_port)) == 1                 # no second DOSE was sent


def test_second_sms_1_while_running_is_refused_audited_and_answered(tmp_path, monkeypatch):
    # Found in the UI test on the Pi (10 Dec 2026): the refusal was neither audited nor answered.
    client, fake_port, _, dose_id = start_running_dose(tmp_path, monkeypatch)

    second_reply = client.post("/api/sms/reply", json={"sender": "+910000000001", "text": "1", "dose_id": dose_id})

    assert second_reply.status_code == 409 and second_reply.json()["detail"] == "dose is already running"
    assert f"REFUSED approval of dose {dose_id}: it is already running" in audit_actions(client)
    assert client.app.state.gateway.sent[-1][1] == "Sajag: not approved. dose is already running"
    assert "Sent refusal SMS" in audit_actions(client)
    assert commands_sent(fake_port) == [f"DOSE {FULL_VALVE_SECONDS_FOR_300_LITRES}"]   # valve untouched


def test_valve_failure_via_sms_sends_only_the_valve_failure_sms(tmp_path, monkeypatch):
    client, _, _ = make_app_with_fake_uno(tmp_path, monkeypatch, {})   # the Uno never answers
    dose_id = propose_300_litres(client)

    reply = client.post("/api/sms/reply", json={"sender": "+910000000001", "text": "1", "dose_id": dose_id})

    assert reply.status_code == 502
    sent_bodies = [body for _, body in client.app.state.gateway.sent]
    assert len(sent_bodies) == 1 and "the valve did NOT open" in sent_bodies[0]


def test_sms_audit_says_signal_returned_only_after_a_real_offline_period(tmp_path, monkeypatch):
    client, _, _, _ = start_running_dose(tmp_path, monkeypatch)      # approved while online
    actions = audit_actions(client)
    assert "Sent approval SMS" in actions
    assert not any("after signal returned" in action for action in actions)


# ---------------- heartbeats and valve events
def test_heartbeats_are_sent_while_running_and_stop_after_completion(tmp_path, monkeypatch):
    client, fake_port, fake_clock, dose_id = start_running_dose(tmp_path, monkeypatch)
    valve_service = client.app.state.valve

    for _ in range(3):
        fake_clock.advance(3)
        valve_service.run_one_cycle()
    fake_clock.advance(1)                                      # not due yet: 1 s after the last one
    valve_service.run_one_cycle()
    assert commands_sent(fake_port).count("HEARTBEAT") == 3

    fake_port.lines_still_to_send.append(DOSE_COMPLETE_LINE)
    for _ in range(3):
        fake_clock.advance(3)
        valve_service.run_one_cycle()

    assert commands_sent(fake_port).count("HEARTBEAT") == 3   # none after the dose completed
    assert latest_dose_status(client) == "completed"
    valve_state = client.get("/api/valve/state").json()
    assert valve_state["valve"] == "closed" and valve_state["last_close_reason"] == "dose complete"
    assert any(action.startswith(f"Dose {dose_id} completed") for action in audit_actions(client))


def test_heartbeat_lost_event_aborts_the_dose(tmp_path, monkeypatch):
    client, fake_port, _, dose_id = start_running_dose(tmp_path, monkeypatch)
    fake_port.lines_still_to_send.append(HEARTBEAT_LOST_LINE)

    client.app.state.valve.run_one_cycle()

    assert latest_dose_status(client) == "aborted (heartbeat lost)"
    assert any(action.startswith(f"Dose {dose_id} aborted (heartbeat lost)") for action in audit_actions(client))
    assert client.get("/api/audit/verify").json()["chain_ok"]


@pytest.mark.parametrize("close_reason", ["unknown command", "command too long", "partial command dropped"])
def test_uno_closing_the_valve_after_a_bad_command_aborts_the_dose(tmp_path, monkeypatch, close_reason):
    # Since the relay branch the sketch closes the valve when it cannot understand a line.
    client, fake_port, _, dose_id = start_running_dose(tmp_path, monkeypatch)
    fake_port.lines_still_to_send.append(
        ('{"device":"uno","event":"valve closed","reason":"' + close_reason + '","open_ms":4210}\r\n').encode())

    client.app.state.valve.run_one_cycle()

    assert latest_dose_status(client) == f"aborted ({close_reason})"
    assert client.get("/api/valve/state").json()["valve"] == "closed"
    assert any(action.startswith(f"Dose {dose_id} aborted ({close_reason})") for action in audit_actions(client))


def test_water_readings_are_saved_by_the_backend_when_it_owns_the_port(tmp_path, monkeypatch):
    client, fake_port, _, _ = start_running_dose(tmp_path, monkeypatch)
    fake_port.lines_still_to_send.append(WATER_LINE)

    client.app.state.valve.run_one_cycle()

    water_reading = client.get("/api/readings/latest").json()["water_sensor"]
    assert water_reading["values"] == {"raw_value": 312, "voltage": 1.52} and water_reading["simulated"] is False


# ---------------- stop
def test_stop_sends_stop_and_reports_closed_after_the_uno_confirms(tmp_path, monkeypatch):
    client, fake_port, fake_clock, dose_id = start_running_dose(tmp_path, monkeypatch, {"STOP": [STOP_CLOSED_LINE]})

    stop_result = client.post(f"/api/dose/{dose_id}/stop", json={"who": "farmer"}).json()

    assert commands_sent(fake_port)[-1] == "STOP"
    assert stop_result["valve_closed_confirmed"] is True and stop_result["status"] == "stopped"
    assert stop_result["valve_command"] == "closed (confirmed by the Uno)"
    assert client.get("/api/valve/state").json()["valve"] == "closed"
    fake_clock.advance(3)
    client.app.state.valve.run_one_cycle()
    assert "HEARTBEAT" not in commands_sent(fake_port)


def test_unconfirmed_stop_is_not_reported_as_closed(tmp_path, monkeypatch):
    client, fake_port, fake_clock, dose_id = start_running_dose(tmp_path, monkeypatch)   # STOP gets no reply

    stop_response = client.post(f"/api/dose/{dose_id}/stop", json={"who": "farmer"})

    assert stop_response.status_code == 502 and "NOT confirmed closed" in stop_response.json()["detail"]
    assert latest_dose_status(client) == "stop not confirmed"
    assert client.get("/api/valve/state").json()["valve"] == "open"       # we do not know it closed
    assert any("NOT confirmed" in action for action in audit_actions(client))
    # Heartbeats stop, so the Uno's own 10 s cut-off closes the valve ...
    fake_clock.advance(3)
    client.app.state.valve.run_one_cycle()
    assert "HEARTBEAT" not in commands_sent(fake_port)
    # ... and when it reports that, the dose is finally stopped.
    fake_port.lines_still_to_send.append(HEARTBEAT_LOST_LINE)
    client.app.state.valve.run_one_cycle()
    assert latest_dose_status(client) == "stopped"


def test_app_shutdown_sends_stop_first(tmp_path, monkeypatch):
    client, fake_port, _ = make_app_with_fake_uno(tmp_path, monkeypatch, {
        f"DOSE {FULL_VALVE_SECONDS_FOR_300_LITRES}": [dose_accepted_line(FULL_VALVE_SECONDS_FOR_300_LITRES)],
        "STOP": [STOP_CLOSED_LINE]})
    with client:                                    # runs the app's start-up and shut-down
        approve(client, propose_300_litres(client))
    assert commands_sent(fake_port)[-1] == "STOP"
    assert fake_port.closed
    database_connection = client.app.state.conn
    assert database_connection.execute("SELECT status FROM doses").fetchone()[0] == "stopped"
    last_audit_action = database_connection.execute("SELECT action FROM audit ORDER BY id DESC").fetchone()[0]
    assert "backend shut down (STOP confirmed)" in last_audit_action


# ---------------- mock mode, start-up checks
def test_mock_valve_runs_a_whole_dose_with_no_hardware(tmp_path, monkeypatch):
    monkeypatch.setenv("SAJAG_DEMO_MODE", "1")
    monkeypatch.setenv("SAJAG_DEMO_VALVE_SECONDS", "1")
    mock_driver = MockValveDriver()
    fast_valve_service = ValveService(mock_driver, "mock", heartbeat_interval_seconds=0.05,
                                      background_loop_seconds=0.01)
    with TestClient(create_app(str(tmp_path / "mock.db"), valve_service=fast_valve_service)) as client:
        approval = approve(client, propose_300_litres(client)).json()
        assert approval["status"] == "running" and approval["valve"]["driver"] == "mock"
        waiting = threading.Event()
        for _ in range(250):                        # up to 5 s; the real background thread does the work
            if latest_dose_status(client) == "completed":
                break
            waiting.wait(0.02)
        assert latest_dose_status(client) == "completed"
    assert mock_driver.commands_received[0] == "DOSE 1"
    assert "HEARTBEAT" in mock_driver.commands_received


def test_default_valve_is_the_mock_one(tmp_path):
    client = TestClient(create_app(str(tmp_path / "default.db")))
    valve_state = client.get("/api/valve/state").json()
    assert valve_state["driver"] == "mock" and valve_state["available"] is True


def test_uno_chosen_but_missing_starts_unavailable_and_never_pretends(tmp_path, monkeypatch):
    monkeypatch.setenv("SAJAG_VALVE", "uno")

    def port_is_missing(*arguments, **keyword_arguments):
        raise serial.SerialException("could not open port /dev/fake-uno")
    monkeypatch.setattr(uno_serial_bridge.serial, "Serial", port_is_missing)
    client = TestClient(create_app(str(tmp_path / "missing.db")))

    valve_state = client.get("/api/valve/state").json()
    assert valve_state["driver"] == "uno" and valve_state["available"] is False
    assert "Arduino Uno not found" in valve_state["unavailable_reason"]
    dose_id = propose_300_litres(client)
    approval = approve(client, dose_id)
    assert approval.status_code == 503 and approval.json()["detail"].startswith("Valve unavailable")
    assert latest_dose_status(client) == "proposed"
    actions = audit_actions(client)
    assert any(action.startswith("Valve unavailable at start-up (uno)") for action in actions)
    assert any(action.startswith(f"BLOCKED dose {dose_id}: valve unavailable") for action in actions)


@pytest.mark.parametrize(("variable_name", "bad_value"),
                         [("SAJAG_VALVE", "real"), ("SAJAG_DEMO_VALVE_SECONDS", "0"),
                          ("SAJAG_DEMO_VALVE_SECONDS", "ten")])
def test_bad_valve_settings_stop_start_up(tmp_path, monkeypatch, variable_name, bad_value):
    monkeypatch.setenv("SAJAG_DEMO_MODE", "1")
    monkeypatch.setenv(variable_name, bad_value)
    with pytest.raises(ValueError, match=variable_name):
        create_app(str(tmp_path / "bad.db"))


def test_doses_left_running_by_a_crash_are_aborted_at_start_up(tmp_path):
    database_path = str(tmp_path / "crash.db")
    first_client = TestClient(create_app(database_path))
    dose_id = propose_300_litres(first_client)
    assert approve(first_client, dose_id).json()["status"] == "running"

    restarted_client = TestClient(create_app(database_path))   # as if the Pi had crashed

    assert latest_dose_status(restarted_client) == "aborted (backend restarted)"
    assert restarted_client.get("/api/valve/state").json()["valve"] == "closed"
