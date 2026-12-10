"""Shared pytest set-up for the hardware-free tests.

These tests never touch real sensors: they hand the drivers fake I2C buses and
fake serial ports (see fake_hardware.py), so they run on a laptop or on GitHub's
CI servers. pyproject.toml puts raspberry_pi/ on the import path.
"""

import time

import pytest


@pytest.fixture(autouse=True)
def skip_real_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    """Drivers sleep to let real chips settle; fake chips don't need it, so tests stay fast."""
    monkeypatch.setattr(time, "sleep", lambda seconds: None)


@pytest.fixture(autouse=True)
def keep_test_databases_out_of_the_repo(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """Anything that opens the default database (data_logger.main(), create_app() with no
    path) gets a throw-away file in tmp_path, never raspberry_pi/data/sajag.db."""
    monkeypatch.setenv("SAJAG_DB_PATH", str(tmp_path / "test_default.db"))


@pytest.fixture(autouse=True)
def valve_and_demo_settings_come_only_from_the_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """A SAJAG_VALVE=uno or SAJAG_DEMO_MODE=1 left set in your terminal must not change the
    tests: every test starts with the mock valve and demo mode off, and sets what it needs."""
    for variable_name in ("SAJAG_VALVE", "SAJAG_DEMO_MODE", "SAJAG_DEMO_VALVE_SECONDS"):
        monkeypatch.delenv(variable_name, raising=False)
