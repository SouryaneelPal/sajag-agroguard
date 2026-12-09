"""Local SQLite store. WAL mode + synchronous=FULL means a power cut or crash
never corrupts saved data. This is what makes the app 'crash-safe'."""
import sqlite3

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
"""

def connect(path="sajag.db"):
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.executescript(SCHEMA)
    return conn
