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
