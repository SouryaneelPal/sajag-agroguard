"""The systemd notify helper (READY / WATCHDOG) and the health checks that decide the pings."""

import asyncio
import os
import socket
import threading

import pytest
from fastapi.testclient import TestClient

from app import systemd_notify
from app.main import create_app
from app.valve import MockValveDriver, ValveService

needs_unix_sockets = pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="needs Unix sockets (Linux/macOS)")


@pytest.fixture
def fake_systemd_socket(tmp_path):
    """A datagram socket standing in for systemd's notify socket. Yields (address, receiver)."""
    # Unix socket paths must be short (about 100 characters), and tmp_path can be longer.
    socket_folder = tmp_path if len(str(tmp_path)) < 80 else None
    socket_path = os.path.join(str(socket_folder) if socket_folder else "/tmp", f"sajag-notify-{os.getpid()}.sock")
    receiver = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    receiver.bind(socket_path)
    receiver.settimeout(2)
    yield socket_path, receiver
    receiver.close()
    os.unlink(socket_path)


def test_without_notify_socket_nothing_is_sent():
    assert systemd_notify.notify_systemd("READY=1", environment={}) is False
    assert systemd_notify.watchdog_ping_interval_seconds(environment={}) is None


@needs_unix_sockets
def test_ready_and_watchdog_messages_reach_the_socket(fake_systemd_socket):
    socket_path, receiver = fake_systemd_socket
    environment = {"NOTIFY_SOCKET": socket_path}

    assert systemd_notify.notify_systemd("READY=1", environment=environment) is True
    assert systemd_notify.notify_systemd("WATCHDOG=1", environment=environment) is True

    assert receiver.recv(100) == b"READY=1"
    assert receiver.recv(100) == b"WATCHDOG=1"


def test_watchdog_interval_is_half_of_watchdog_usec():
    environment = {"NOTIFY_SOCKET": "/run/systemd/notify", "WATCHDOG_USEC": "30000000"}
    assert systemd_notify.watchdog_ping_interval_seconds(environment=environment) == 15.0


@pytest.mark.parametrize("environment", [
    {"WATCHDOG_USEC": "30000000"},                                                   # no socket
    {"NOTIFY_SOCKET": "/run/systemd/notify", "WATCHDOG_USEC": "soon"},               # not a number
    {"NOTIFY_SOCKET": "/run/systemd/notify", "WATCHDOG_USEC": "0"},                  # watchdog off
    {"NOTIFY_SOCKET": "/run/systemd/notify", "WATCHDOG_USEC": "30000000", "WATCHDOG_PID": "1"},  # other process
])
def test_watchdog_stays_off_when_it_is_not_meant_for_us(environment):
    assert systemd_notify.watchdog_ping_interval_seconds(environment=environment) is None


def test_ping_is_sent_only_while_healthy():
    messages_sent = []
    def remember(message):
        messages_sent.append(message)
        return True
    assert systemd_notify.send_watchdog_ping_if_healthy(True, remember) is True
    assert systemd_notify.send_watchdog_ping_if_healthy(False, remember) is False
    assert messages_sent == ["WATCHDOG=1"]


def test_watchdog_loop_stops_pinging_when_the_app_becomes_unhealthy():
    messages_sent = []
    health_answers = iter([True, True, False, False, False])

    async def run_a_few_rounds():
        watchdog_task = asyncio.create_task(systemd_notify.feed_watchdog_while_healthy(
            lambda: next(health_answers, False), 0.01, notify=lambda message: messages_sent.append(message)))
        await asyncio.sleep(0.2)
        watchdog_task.cancel()

    asyncio.run(run_a_few_rounds())
    assert messages_sent == ["WATCHDOG=1", "WATCHDOG=1"]


def test_a_health_check_that_hangs_or_crashes_counts_as_unhealthy():
    messages_sent = []
    release_the_hanging_check = threading.Event()

    def hanging_check():
        release_the_hanging_check.wait(5)
        return True

    def crashing_check():
        raise RuntimeError("database is gone")

    async def run_one_round(health_check):
        watchdog_task = asyncio.create_task(systemd_notify.feed_watchdog_while_healthy(
            health_check, 0.01, notify=lambda message: messages_sent.append(message),
            health_check_timeout_seconds=0.05))
        await asyncio.sleep(0.15)
        watchdog_task.cancel()
        release_the_hanging_check.set()   # let the stuck worker thread end, so asyncio.run can finish

    asyncio.run(run_one_round(hanging_check))
    asyncio.run(run_one_round(crashing_check))
    assert messages_sent == []


# ---------------- the valve loop's health
def test_valve_loop_is_healthy_only_while_its_thread_runs():
    valve_service = ValveService(MockValveDriver(), "mock", background_loop_seconds=0.01)
    assert valve_service.is_background_loop_healthy() is False          # thread not started yet
    valve_service.start_background_thread()
    assert valve_service.is_background_loop_healthy() is True
    valve_service.shutdown()
    assert valve_service.is_background_loop_healthy() is False          # thread stopped


def test_a_loop_that_stops_making_progress_is_unhealthy():
    valve_service = ValveService(MockValveDriver(), "mock", background_loop_seconds=3600)   # loop never wakes
    valve_service.start_background_thread()
    try:
        valve_service.last_loop_pass_finished_at -= 20
        assert valve_service.is_background_loop_healthy(maximum_silence_seconds=15) is False
    finally:
        valve_service.shutdown()


def test_no_valve_driver_means_nothing_to_watch():
    unavailable_valve_service = ValveService(None, "uno", unavailable_reason="no Uno in this test")
    assert unavailable_valve_service.is_background_loop_healthy() is True


# ---------------- the whole app under a fake systemd
@needs_unix_sockets
def test_app_says_ready_and_feeds_the_watchdog_under_systemd(tmp_path, monkeypatch, fake_systemd_socket):
    socket_path, receiver = fake_systemd_socket
    monkeypatch.setenv("NOTIFY_SOCKET", socket_path)
    monkeypatch.setenv("WATCHDOG_USEC", "100000")                      # 0.1 s -> ping every 0.05 s
    fast_valve_service = ValveService(MockValveDriver(), "mock", background_loop_seconds=0.01)
    with TestClient(create_app(str(tmp_path / "notify.db"), valve_service=fast_valve_service)):
        assert receiver.recv(100) == b"READY=1"
        assert receiver.recv(100) == b"WATCHDOG=1"
        fast_valve_service.stop_background_thread.set()                # the valve loop stops: unhealthy
        fast_valve_service.background_thread.join(2)
        receiver.settimeout(0.3)
        messages_after_the_loop_stopped = []
        try:
            while True:
                messages_after_the_loop_stopped.append(receiver.recv(100))
        except TimeoutError:
            pass
        # At most one ping that was already on its way; then the pings stop.
        assert messages_after_the_loop_stopped.count(b"WATCHDOG=1") <= 1
    receiver.settimeout(2)
    assert receiver.recv(100) == b"STOPPING=1"
