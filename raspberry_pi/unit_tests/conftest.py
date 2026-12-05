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
