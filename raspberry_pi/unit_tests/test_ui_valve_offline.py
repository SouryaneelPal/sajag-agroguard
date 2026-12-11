"""The UI prototype in a headless browser, against the real backend with the mock valve.

Checks that while the Pi is not answering, the valve is shown as "unknown (Pi offline)" with
no countdown, and that its real state comes back when the Pi answers again. Also checks the
"Simulated: ..." chip (hidden on the Live sensors screen, where the readings are real).

Needs Playwright and its Chromium (pip install playwright && playwright install chromium).
Without them these tests are skipped, so the rest of the suite still runs anywhere. CI sets
SAJAG_REQUIRE_BROWSER_TESTS=1, which turns a missing browser into a failure instead.
"""

from __future__ import annotations

import json
import os
import re
import socket
import threading
import urllib.request

import pytest

from app.main import create_app
from app.valve import MockValveDriver, ValveService

BROWSER_TESTS_REQUIRED = os.getenv("SAJAG_REQUIRE_BROWSER_TESTS") == "1"


def skip_or_fail(reason: str) -> None:
    if BROWSER_TESTS_REQUIRED:
        pytest.fail(f"{reason} (SAJAG_REQUIRE_BROWSER_TESTS=1, so this is an error)")
    pytest.skip(reason, allow_module_level=True)


try:
    from playwright import sync_api
except ImportError:
    skip_or_fail("Playwright is not installed")

# Every request the page makes to the Pi: /api/... and /health. Blocking them = Pi offline.
PI_REQUESTS = re.compile(r"/(api/|health)")
# The page marks the Pi offline at the first failed request, and polls every second.
WAIT_MILLISECONDS = 10_000


def free_port() -> int:
    with socket.socket() as probe_socket:
        probe_socket.bind(("127.0.0.1", 0))
        return probe_socket.getsockname()[1]


def post_json(base_url: str, path: str, body: dict) -> dict:
    request = urllib.request.Request(base_url + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read())


@pytest.fixture
def backend_url(tmp_path):
    """The backend (mock valve, real clock) served by uvicorn in a thread, with one dose running."""
    import uvicorn

    port = free_port()
    application = create_app(str(tmp_path / "ui.db"), valve_service=ValveService(MockValveDriver(), "mock"))
    server = uvicorn.Server(uvicorn.Config(application, host="127.0.0.1", port=port, log_level="warning"))
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()
    waiting = threading.Event()        # time.sleep is switched off in these tests (conftest.py)
    for _ in range(200):
        if server.started:
            break
        waiting.wait(0.05)
    assert server.started, "the test backend did not start"
    base_url = f"http://127.0.0.1:{port}"
    # Zone 7 at 20 %: 300 L, about 82 min, so the valve stays open for the whole test.
    dose_id = post_json(base_url, "/api/dose/propose", {"zone": 7, "now_pct": 20})["dose_id"]
    assert post_json(base_url, f"/api/dose/{dose_id}/approve", {"who": "farmer"})["status"] == "running"
    yield base_url
    server.should_exit = True
    server_thread.join(timeout=10)


@pytest.fixture
def page(backend_url):
    with sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except sync_api.Error as launch_error:
            skip_or_fail(f"Chromium for Playwright is not installed: {launch_error}")
        browser_page = browser.new_page()
        browser_page.goto(backend_url + "/ui/ui-prototype.html")
        # The page has loaded the running dose from the Pi and shows its countdown.
        sync_api.expect(browser_page.locator(".hero .st")).to_have_text("Watering now", timeout=WAIT_MILLISECONDS)
        yield browser_page
        browser.close()


def open_tab(browser_page, tab_name: str) -> None:
    browser_page.click(f'button[data-t="{tab_name}"]')


def test_valve_is_unknown_while_the_pi_is_offline_and_comes_back_after(page) -> None:
    expect = sync_api.expect
    open_tab(page, "doses")
    expect(page.locator("#valveLive")).to_contain_text(re.compile(r"Open: \d+ min \d+ s left"))

    page.route(PI_REQUESTS, lambda route: route.abort())          # the Pi stops answering
    expect(page.locator("#piContactChip")).to_have_attribute("data-contact-state", "offline",
                                                             timeout=WAIT_MILLISECONDS)
    valve_card = page.locator("#valveLive")
    expect(valve_card).to_contain_text("Unknown (Pi offline)")
    expect(valve_card).not_to_contain_text("left")                # no countdown
    expect(valve_card).not_to_contain_text("Open")                # no last known state
    frozen_text = valve_card.inner_text()
    page.wait_for_timeout(2500)                                   # two more failed polls
    assert valve_card.inner_text() == frozen_text
    expect(page.locator(".scr")).to_contain_text("Status")
    expect(page.locator(".scr")).not_to_contain_text("Valve open")
    open_tab(page, "home")
    expect(page.locator(".hero .st")).to_have_text("Valve: unknown (Pi offline)")
    expect(page.locator(".hero")).not_to_contain_text("Watering now")

    page.unroute(PI_REQUESTS)                                     # the Pi answers again
    expect(page.locator("#piContactChip")).to_have_attribute("data-contact-state", "live",
                                                             timeout=WAIT_MILLISECONDS)
    expect(page.locator(".hero .st")).to_have_text("Watering now", timeout=WAIT_MILLISECONDS)
    open_tab(page, "doses")
    expect(page.locator("#valveLive")).to_contain_text(re.compile(r"Open: \d+ min \d+ s left"),
                                                       timeout=WAIT_MILLISECONDS)


def test_simulated_chip_says_what_is_simulated_and_is_hidden_on_live_sensors(page) -> None:
    expect = sync_api.expect
    chips = page.locator(".chips")
    expect(chips).to_contain_text("Simulated: SMS, crawler, camera, e-nose, mic, soil probe")
    expect(chips).not_to_contain_text("demo switches")

    open_tab(page, "sensors")
    expect(page.locator("#liveSensors")).to_be_visible()
    expect(chips).not_to_contain_text("Simulated")
    expect(chips).to_contain_text("Pi:")                          # the other chips are still there

    open_tab(page, "home")
    expect(chips).to_contain_text("Simulated:")
