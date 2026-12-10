"""Tell systemd how the backend is doing (the sd_notify protocol), with no extra package.

When systemd starts the backend (raspberry_pi/deploy/sajag-backend.service, Type=notify),
it puts the address of a small socket in the NOTIFY_SOCKET environment variable. We send
short text messages to it:
    READY=1     the app has started (systemd waits for this before calling it "active")
    WATCHDOG=1  "I am still alive". With WatchdogSec= set, systemd restarts the backend
                if this stops arriving in time, so a FROZEN program gets restarted, not
                only a crashed one.
    STOPPING=1  the app is shutting down on purpose.

WATCHDOG=1 is only sent while the app is really healthy (see feed_watchdog_while_healthy),
otherwise a half-frozen app could keep itself alive forever.

The Uno's own 10-second heartbeat timeout is still the LAST safety net: if the Pi freezes,
no HEARTBEAT reaches the Uno and it closes the valve by itself within 10 s, long before
systemd's watchdog restarts the backend. The watchdog only gets the backend running again.

Without NOTIFY_SOCKET (tests, a laptop, uvicorn started by hand) every function here does
nothing, so nothing changes outside systemd.
"""

from __future__ import annotations

import asyncio
import os
import socket
from collections.abc import Callable, Mapping

# The health check must answer within this time, or it counts as "not healthy".
HEALTH_CHECK_TIMEOUT_SECONDS = 10.0


def notify_systemd(message: str, environment: Mapping[str, str] | None = None) -> bool:
    """Send one sd_notify message. Returns True if it was sent, False if not under systemd."""
    environment = os.environ if environment is None else environment
    socket_address = environment.get("NOTIFY_SOCKET")
    if not socket_address or not hasattr(socket, "AF_UNIX"):
        return False
    if socket_address.startswith("@"):
        # "@name" is Linux's "abstract" socket: its real address starts with a zero byte.
        socket_address = "\0" + socket_address[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notify_socket:
        notify_socket.connect(socket_address)
        notify_socket.sendall(message.encode("utf-8"))
    return True


def watchdog_ping_interval_seconds(environment: Mapping[str, str] | None = None) -> float | None:
    """How often to send WATCHDOG=1, or None when systemd's watchdog is off.

    systemd sets WATCHDOG_USEC (microseconds) from WatchdogSec=. Pinging at half of it is
    what systemd's own documentation recommends, so one late ping is not yet a failure."""
    environment = os.environ if environment is None else environment
    watchdog_microseconds_text = environment.get("WATCHDOG_USEC")
    if not watchdog_microseconds_text or not environment.get("NOTIFY_SOCKET"):
        return None
    # WATCHDOG_PID, when set, names the one process the watchdog is meant for.
    watchdog_process_id_text = environment.get("WATCHDOG_PID")
    if watchdog_process_id_text and watchdog_process_id_text != str(os.getpid()):
        return None
    try:
        watchdog_microseconds = int(watchdog_microseconds_text)
    except ValueError:
        return None
    return watchdog_microseconds / 1_000_000 / 2 if watchdog_microseconds > 0 else None


def send_watchdog_ping_if_healthy(app_is_healthy: bool, notify: Callable[[str], bool] = notify_systemd) -> bool:
    """Send WATCHDOG=1 only when healthy. Returns True if a ping was sent."""
    if not app_is_healthy:
        return False
    notify("WATCHDOG=1")
    return True


async def feed_watchdog_while_healthy(is_healthy: Callable[[], bool], ping_interval_seconds: float,
                                      notify: Callable[[str], bool] = notify_systemd,
                                      health_check_timeout_seconds: float = HEALTH_CHECK_TIMEOUT_SECONDS) -> None:
    """Runs as a task inside the web server's event loop until it is cancelled.

    Because it runs in the event loop, a frozen event loop also stops the pings. The health
    check itself runs in a worker thread with a time limit, because it may wait for locks:
    a check that hangs counts as unhealthy instead of freezing the event loop."""
    while True:
        await asyncio.sleep(ping_interval_seconds)
        try:
            app_is_healthy = await asyncio.wait_for(asyncio.to_thread(is_healthy), health_check_timeout_seconds)
        except Exception:   # too slow (TimeoutError) or crashed: "not healthy", never a crash here
            app_is_healthy = False
        send_watchdog_ping_if_healthy(app_is_healthy, notify)
