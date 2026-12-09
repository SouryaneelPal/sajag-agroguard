"""Local SQLite store. WAL mode + synchronous=FULL means a power cut or crash
never corrupts saved data. This is what makes the app 'crash-safe'.

Both the web app (app/main.py) and the sensor logger (data_logger.py) use this
module, so they share one database file and one way of opening it."""
import json
import os
import sqlite3
from pathlib import Path

# raspberry_pi/data/sajag.db, worked out from this file's location so it is the same
# whichever folder the program is started from. *.db files are git-ignored.
DEFAULT_DATABASE_PATH = Path(__file__).resolve().parents[1] / "data" / "sajag.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL, who TEXT NOT NULL, action TEXT NOT NULL,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
  BEGIN SELECT RAISE(ABORT,'audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
  BEGIN SELECT RAISE(ABORT,'audit log is append-only'); END;
CREATE TABLE IF NOT EXISTS doses(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  zone INTEGER NOT NULL, kind TEXT NOT NULL,
  amount REAL NOT NULL, unit TEXT NOT NULL, cap REAL NOT NULL,
  was_capped INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'proposed');
CREATE TABLE IF NOT EXISTS sms_outbox(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  to_number TEXT NOT NULL, body TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'PENDING');
-- Offline scan / dose / audit payloads wait here until the network returns.
CREATE TABLE IF NOT EXISTS cloud_sync_queue(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,                       -- 'scan' | 'dose' | 'audit'
  payload TEXT NOT NULL,                    -- JSON
  status TEXT NOT NULL DEFAULT 'PENDING',   -- PENDING | DONE
  attempts INTEGER NOT NULL DEFAULT 0,
  next_try REAL NOT NULL,                   -- unix time of next attempt
  created_ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS whitelist(number TEXT PRIMARY KEY, farm TEXT NOT NULL);
-- Active KVK caps ('water' in L, 'urea' in g), so a lowered cap survives a restart.
CREATE TABLE IF NOT EXISTS kvk_caps(kind TEXT PRIMARY KEY, cap REAL NOT NULL);
-- One row per sensor per logging cycle, written by data_logger.py.
-- values_json holds only the values the sensor really gave this cycle (never guesses).
-- simulated is 0 for real hardware; 1 is reserved for simulator / test data.
CREATE TABLE IF NOT EXISTS sensor_readings(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  timestamp TEXT NOT NULL,                  -- local time with UTC offset, ISO 8601
  sensor TEXT NOT NULL,                     -- e.g. 'hcsr04', 'water_sensor', 'gps'
  values_json TEXT NOT NULL,                -- e.g. {"distance_centimetres": 36.2}
  simulated INTEGER NOT NULL DEFAULT 0 CHECK (simulated IN (0, 1)));
CREATE INDEX IF NOT EXISTS sensor_readings_by_sensor ON sensor_readings(sensor, simulated, id);
"""

def database_path_from_environment():
    """SAJAG_DB_PATH if it is set, otherwise raspberry_pi/data/sajag.db."""
    return Path(os.getenv("SAJAG_DB_PATH", str(DEFAULT_DATABASE_PATH)))


def connect(path="sajag.db"):
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.executescript(SCHEMA)
    return conn


def save_sensor_reading(conn, timestamp_text, sensor_name, sensor_values, simulated=False):
    """Store one sensor's values for one logging cycle. Empty values are not allowed:
    a sensor that gave nothing this cycle must simply not be saved."""
    if not sensor_values:
        raise ValueError(f"no values to save for {sensor_name}")
    conn.execute("INSERT INTO sensor_readings(timestamp, sensor, values_json, simulated) VALUES(?,?,?,?)",
                 (timestamp_text, sensor_name, json.dumps(sensor_values), int(bool(simulated))))
    conn.commit()


def latest_real_sensor_readings(conn):
    """The newest real (simulated = 0) reading for each sensor, keyed by sensor name.
    "Newest" means the last one saved, so a clock change on the Pi cannot reorder them."""
    latest_rows = conn.execute(
        "SELECT sensor, timestamp, values_json FROM sensor_readings WHERE id IN "
        "(SELECT MAX(id) FROM sensor_readings WHERE simulated = 0 GROUP BY sensor) ORDER BY sensor").fetchall()
    return {sensor_name: {"timestamp": timestamp_text, "values": json.loads(values_json), "simulated": False}
            for sensor_name, timestamp_text, values_json in latest_rows}
