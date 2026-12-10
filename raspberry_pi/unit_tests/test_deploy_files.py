"""Checks on the systemd unit files, the settings file and the install scripts in deploy/.

These are plain text checks, so they run anywhere. If systemd-analyze is installed
(Linux CI), the unit files are also checked by systemd itself.
"""

import configparser
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import data_logger

RASPBERRY_PI_FOLDER = Path(__file__).resolve().parent.parent
DEPLOY_FOLDER = RASPBERRY_PI_FOLDER / "deploy"
BACKEND_UNIT_PATH = DEPLOY_FOLDER / "sajag-backend.service"
LOGGER_UNIT_PATH = DEPLOY_FOLDER / "sajag-logger.service"
ENV_EXAMPLE_PATH = DEPLOY_FOLDER / "sajag.env.example"
PI_REPO_FOLDER = "/home/souryaneel/sajag-agroguard"
PI_VENV_PYTHON = "/home/souryaneel/agroguard-venv/bin/python"


def read_unit_file(unit_path: Path) -> configparser.ConfigParser:
    """Read a unit file into sections. Keys keep their case (systemd keys are case-sensitive)."""
    unit_parser = configparser.ConfigParser(interpolation=None, strict=True)
    unit_parser.optionxform = str
    unit_parser.read_string(unit_path.read_text())
    return unit_parser


def read_env_file(env_path: Path) -> dict:
    """Read KEY=value lines, skipping comments and blank lines."""
    settings = {}
    for line in env_path.read_text().splitlines():
        stripped_line = line.strip()
        if not stripped_line or stripped_line.startswith("#"):
            continue
        key, _, value = stripped_line.partition("=")
        settings[key.strip()] = value.strip()
    return settings


@pytest.fixture(params=[BACKEND_UNIT_PATH, LOGGER_UNIT_PATH], ids=["backend", "logger"])
def unit_file(request) -> configparser.ConfigParser:
    return read_unit_file(request.param)


def test_both_units_run_as_the_pi_user_with_the_shared_settings_file(unit_file):
    service = unit_file["Service"]
    assert service["User"] == "souryaneel"
    assert service["WorkingDirectory"] == f"{PI_REPO_FOLDER}/raspberry_pi"
    assert service["EnvironmentFile"] == "/etc/sajag/sajag.env"
    assert service["ExecStart"].startswith(PI_VENV_PYTHON + " ")
    assert unit_file["Install"]["WantedBy"] == "multi-user.target"


def test_both_units_restart_on_failure_but_give_up_after_a_limit(unit_file):
    service = unit_file["Service"]
    assert service["Restart"] == "on-failure"
    assert int(service["RestartSec"]) > 0
    # systemd only reads the start limit from [Unit]; in [Service] it would be ignored.
    assert int(unit_file["Unit"]["StartLimitIntervalSec"]) > 0
    assert int(unit_file["Unit"]["StartLimitBurst"]) > 0
    assert "StartLimitBurst" not in service
    assert int(service["TimeoutStopSec"]) >= 10


def test_backend_listens_on_localhost_only():
    exec_start = read_unit_file(BACKEND_UNIT_PATH)["Service"]["ExecStart"]
    assert "--host 127.0.0.1" in exec_start
    assert "0.0.0.0" not in exec_start
    assert "--port 8000" in exec_start
    assert "app.main:app" in exec_start


def test_backend_uses_the_watchdog_and_stops_with_sigterm():
    service = read_unit_file(BACKEND_UNIT_PATH)["Service"]
    # Type=notify: systemd waits for the app's READY=1 (app/systemd_notify.py).
    assert service["Type"] == "notify"
    watchdog_seconds = int(service["WatchdogSec"])
    # The app pings every WatchdogSec/2, and must survive a slow health check (10 s max).
    assert watchdog_seconds >= 20
    # SIGTERM runs the app's shut-down code, which sends STOP to the Uno.
    assert service["KillSignal"] == "SIGTERM"


def test_logger_stops_with_ctrl_c_so_it_closes_its_sensors():
    service = read_unit_file(LOGGER_UNIT_PATH)["Service"]
    assert service["KillSignal"] == "SIGINT"
    assert "data_logger.py" in service["ExecStart"]
    assert "sajag-backend.service" in read_unit_file(LOGGER_UNIT_PATH)["Unit"]["After"]


def test_files_the_units_point_at_exist_in_the_repo():
    """Every repo path in the units must exist, or the service fails on the Pi."""
    for unit_path in (BACKEND_UNIT_PATH, LOGGER_UNIT_PATH):
        for word in unit_path.read_text().split():
            if word.startswith(PI_REPO_FOLDER + "/"):
                repo_relative_path = word[len(PI_REPO_FOLDER) + 1:]
                assert (RASPBERRY_PI_FOLDER.parent / repo_relative_path).exists(), word
    assert (RASPBERRY_PI_FOLDER / "data_logger.py").exists()


def test_settings_example_keeps_demo_mode_on_with_the_real_valve():
    settings = read_env_file(ENV_EXAMPLE_PATH)
    assert settings["SAJAG_VALVE"] == "uno"
    assert settings["SAJAG_DEMO_MODE"] == "1"
    assert int(settings["SAJAG_DEMO_VALVE_SECONDS"]) > 0
    assert settings["SAJAG_DB_PATH"].startswith("/")
    # The file must explain how to turn demo mode off.
    assert "demo mode" in ENV_EXAMPLE_PATH.read_text().lower()


def test_settings_example_holds_no_secrets():
    text = ENV_EXAMPLE_PATH.read_text().lower()
    for secret_word in ("password", "api_key", "token", "secret"):
        assert secret_word not in text


def test_with_the_settings_file_only_the_backend_opens_the_uno(monkeypatch):
    """Both services read the same file, and SAJAG_VALVE=uno makes the logger skip the Uno."""
    for key, value in read_env_file(ENV_EXAMPLE_PATH).items():
        monkeypatch.setenv(key, value)
    assert data_logger.backend_owns_the_uno() is True


@pytest.mark.parametrize("script_name", ["install_services.sh", "uninstall_services.sh", "wait_for_uno.sh"])
def test_shell_scripts_have_valid_syntax(script_name):
    shell_path = shutil.which("bash") or shutil.which("sh")
    if shell_path is None:
        pytest.skip("no shell available")
    result = subprocess.run([shell_path, "-n", str(DEPLOY_FOLDER / script_name)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_wait_for_uno_does_nothing_without_the_real_valve():
    shell_path = shutil.which("sh")
    if shell_path is None:
        pytest.skip("no sh available")
    result = subprocess.run(
        [shell_path, str(DEPLOY_FOLDER / "wait_for_uno.sh")],
        capture_output=True, text=True, timeout=10, env={"SAJAG_VALVE": "mock", "PATH": "/usr/bin:/bin"},
    )
    assert result.returncode == 0
    assert result.stdout == ""


# Messages from systemd-analyze that mean the unit file itself is written wrongly.
# Other messages (user "souryaneel" missing, no /etc/sajag/sajag.env) are normal on CI.
UNIT_SYNTAX_PROBLEM_WORDS = (
    "Unknown key", "Unknown section", "Invalid", "Failed to parse", "Missing '='", "bad-setting",
)


@pytest.mark.skipif(shutil.which("systemd-analyze") is None, reason="systemd-analyze is not installed here")
def test_systemd_analyze_accepts_the_unit_files(tmp_path):
    # Point the Pi paths at real ones on this machine, so only the file's syntax is judged.
    for unit_path in (BACKEND_UNIT_PATH, LOGGER_UNIT_PATH):
        unit_text = unit_path.read_text()
        unit_text = unit_text.replace(PI_VENV_PYTHON, sys.executable)
        unit_text = unit_text.replace(PI_REPO_FOLDER, str(RASPBERRY_PI_FOLDER.parent))
        (tmp_path / unit_path.name).write_text(unit_text)
    result = subprocess.run(
        ["systemd-analyze", "verify", "--man=no",
         str(tmp_path / BACKEND_UNIT_PATH.name), str(tmp_path / LOGGER_UNIT_PATH.name)],
        capture_output=True, text=True, timeout=60,
    )
    all_output = result.stdout + result.stderr
    syntax_problems = [line for line in all_output.splitlines()
                       if any(problem_word in line for problem_word in UNIT_SYNTAX_PROBLEM_WORDS)]
    assert syntax_problems == [], all_output
