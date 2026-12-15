"""The HW-290 rows on the Live sensors screen (tilt, air pressure, compass), in a headless browser.

The tilt maths lives in the page itself (docs/ui-prototype.html), so its unit tests call the
page's own functions in the browser. The screen tests run the real backend (mock valve) with
readings saved exactly as data_logger.py saves them.

Skipped without Playwright and its Chromium, like test_ui_valve_offline.py (CI requires them).
"""

from __future__ import annotations

import re
import threading
from datetime import datetime, timedelta

import pytest

import data_logger
from app import db
from app.main import create_app
from app.valve import MockValveDriver, ValveService
from test_ui_valve_offline import PI_REQUESTS, WAIT_MILLISECONDS, free_port, skip_or_fail, sync_api

# Made-up test coordinates (a point in the sea), never a real place we use.
TEST_LATITUDE = 11.111111
TEST_LONGITUDE = 22.222222


def logger_row(seconds_ago: float = 0, **columns) -> dict:
    """One data_logger.py row (CSV column names), taken seconds_ago on the Pi's clock."""
    taken_at = datetime.now().astimezone() - timedelta(seconds=seconds_ago)
    return {"timestamp_local": taken_at.isoformat(timespec="seconds"), **columns}


# What our board gave on 15 Dec 2026, tilted and lying still.
TILTED_AND_STILL = {
    "acceleration_x_g": -0.411, "acceleration_y_g": -0.001, "acceleration_z_g": 0.786,
    "rotation_x_degrees_per_second": -1.43, "rotation_y_degrees_per_second": 1.49,
    "rotation_z_degrees_per_second": 1.26, "mpu6050_chip_temperature_celsius": 30.3,
}


@pytest.fixture
def backend(tmp_path):
    """The backend (mock valve) in a thread, plus a database connection like data_logger.py's own."""
    import uvicorn

    database_path = str(tmp_path / "live.db")
    port = free_port()
    application = create_app(database_path, valve_service=ValveService(MockValveDriver(), "mock"))
    server = uvicorn.Server(uvicorn.Config(application, host="127.0.0.1", port=port, log_level="warning"))
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()
    waiting = threading.Event()        # time.sleep is switched off in these tests (conftest.py)
    for _ in range(200):
        if server.started:
            break
        waiting.wait(0.05)
    assert server.started, "the test backend did not start"
    logger_connection = db.connect(database_path)
    yield f"http://127.0.0.1:{port}", logger_connection
    logger_connection.close()
    server.should_exit = True
    server_thread.join(timeout=10)


@pytest.fixture
def browser_page():
    with sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except sync_api.Error as launch_error:
            skip_or_fail(f"Chromium for Playwright is not installed: {launch_error}")
        yield browser.new_page()
        browser.close()


def open_live_sensors(browser_page, base_url: str):
    browser_page.goto(base_url + "/ui/ui-prototype.html")
    browser_page.click('button[data-t="sensors"]')
    live_box = browser_page.locator("#liveSensors")
    sync_api.expect(live_box).to_contain_text("Distance", timeout=WAIT_MILLISECONDS)
    return live_box


def row_for(browser_page, row_name: str):
    return browser_page.locator(".live-row", has=browser_page.locator(".live-name", has_text=row_name))


# ---------------- the tilt maths (the page's own functions)
@pytest.mark.parametrize(("acceleration_in_g", "expected_tilt_degrees"), [
    ((0, 0, 1), 0),            # flat
    ((0, 0, 0.9), 0),          # flat on a board that reads 10 % low, like ours
    ((1, 0, 0), 90),           # on its side
    ((0, -0.9, 0), 90),        # on its other side
    ((0.7071, 0, 0.7071), 45),
    ((0, 0, -1), 180),         # upside down
])
def test_tilt_from_flat(backend, browser_page, acceleration_in_g, expected_tilt_degrees) -> None:
    base_url, _ = backend
    browser_page.goto(base_url + "/ui/ui-prototype.html")
    tilt_degrees = browser_page.evaluate("values => tiltFromFlatDegrees(...values)", list(acceleration_in_g))
    assert tilt_degrees == pytest.approx(expected_tilt_degrees, abs=0.01)


@pytest.mark.parametrize("acceleration_in_g", [(0, 0, 0), (0.01, 0.02, 0.0), (None, 0, 1), (0, "1", 1)])
def test_no_tilt_is_made_up_from_missing_or_impossible_values(backend, browser_page, acceleration_in_g) -> None:
    base_url, _ = backend
    browser_page.goto(base_url + "/ui/ui-prototype.html")
    assert browser_page.evaluate("values => tiltFromFlatDegrees(...values)", list(acceleration_in_g)) is None


def test_moving_or_still_from_the_gyro(backend, browser_page) -> None:
    base_url, _ = backend
    browser_page.goto(base_url + "/ui/ui-prototype.html")
    is_moving = "values => boardIsMoving(...values)"
    assert browser_page.evaluate(is_moving, [-1.43, 1.49, 1.26]) is False     # our board lying still
    assert browser_page.evaluate(is_moving, [0, -25, 0]) is True
    assert browser_page.evaluate(is_moving, [None, 0, 0]) is None


# ---------------- the screen
def test_hw290_rows_show_tilt_pressure_and_compass(backend, browser_page) -> None:
    base_url, logger_connection = backend
    data_logger.save_reading_to_database(logger_connection, logger_row(
        ultrasonic_distance_centimetres=36.2, bmp180_pressure_hectopascals=1008.63,
        bmp180_air_temperature_celsius=29.2, compass_heading_degrees=159.5, **TILTED_AND_STILL))

    open_live_sensors(browser_page, base_url)

    expect = sync_api.expect
    tilt_row = row_for(browser_page, "Tilt (HW-290)")
    expect(tilt_row).to_contain_text("27.6° from flat · Still")
    expect(tilt_row).to_contain_text("Live")
    expect(tilt_row).to_contain_text(re.compile(r"at \d\d:\d\d:\d\d \(\d+ s ago\)"))
    expect(row_for(browser_page, "Air pressure (BMP180)")).to_contain_text("1008.6 hPa")
    compass_row = row_for(browser_page, "Compass (HW-290)")
    expect(compass_row).to_contain_text("Heading 160°")
    expect(compass_row).to_contain_text("Only correct when flat and away from metal.")
    # Big touch targets, like the other rows.
    assert tilt_row.bounding_box()["height"] >= 56


def test_moving_board_and_a_stale_pressure(backend, browser_page) -> None:
    base_url, logger_connection = backend
    one_minute_old_pressure = logger_row(seconds_ago=60, bmp180_pressure_hectopascals=1008.7)
    data_logger.save_reading_to_database(logger_connection, one_minute_old_pressure)
    moving = {**TILTED_AND_STILL, "rotation_y_degrees_per_second": 42.0}
    data_logger.save_reading_to_database(logger_connection, logger_row(**moving))

    open_live_sensors(browser_page, base_url)

    expect = sync_api.expect
    expect(row_for(browser_page, "Tilt (HW-290)")).to_contain_text("· Moving")
    pressure_row = row_for(browser_page, "Air pressure (BMP180)")
    expect(pressure_row).to_contain_text("Stale")
    expect(pressure_row).to_have_class(re.compile(r"\bstale\b"))
    expect(row_for(browser_page, "Compass (HW-290)")).to_contain_text("No reading yet")


def test_missing_hw290_leaves_the_rest_of_the_screen_working(backend, browser_page) -> None:
    base_url, logger_connection = backend
    data_logger.save_reading_to_database(logger_connection, logger_row(ultrasonic_distance_centimetres=29.5))

    open_live_sensors(browser_page, base_url)

    expect = sync_api.expect
    expect(row_for(browser_page, "Distance")).to_contain_text("29.5 cm")
    for row_name in ("Tilt (HW-290)", "Air pressure (BMP180)", "Compass (HW-290)"):
        expect(row_for(browser_page, row_name)).to_contain_text("No reading yet")
        expect(row_for(browser_page, row_name)).not_to_contain_text("0.0")


def test_nothing_is_shown_while_the_pi_is_offline_and_never_a_gps_position(backend, browser_page) -> None:
    base_url, logger_connection = backend
    data_logger.save_reading_to_database(logger_connection, logger_row(
        latitude_degrees=TEST_LATITUDE, longitude_degrees=TEST_LONGITUDE, gps_has_fix=True,
        bmp180_pressure_hectopascals=1008.63, **TILTED_AND_STILL))
    live_box = open_live_sensors(browser_page, base_url)
    sync_api.expect(row_for(browser_page, "Tilt (HW-290)")).to_contain_text("from flat")
    sync_api.expect(row_for(browser_page, "GPS")).to_contain_text("Fix: yes")   # the GPS reading did arrive
    page_text = browser_page.content()
    assert str(TEST_LATITUDE) not in page_text and str(TEST_LONGITUDE) not in page_text

    browser_page.route(PI_REQUESTS, lambda route: route.abort())
    sync_api.expect(live_box).to_contain_text("Cannot reach the Pi", timeout=WAIT_MILLISECONDS)
    sync_api.expect(live_box).not_to_contain_text("from flat")
    sync_api.expect(live_box).not_to_contain_text("hPa")
