"""Append-only audit log. Each row stores the hash of the row before it,
so editing any old row breaks the chain and verify() returns False."""
import hashlib
import time

GENESIS = "0" * 64

def _hash(previous_hash, timestamp_text, who, action):
    return hashlib.sha256(f"{previous_hash}|{timestamp_text}|{who}|{action}".encode()).hexdigest()

def append(conn, who, action):
    last_row = conn.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    previous_hash = last_row[0] if last_row else GENESIS
    timestamp_text = time.strftime("%Y-%m-%dT%H:%M:%S")
    new_hash = _hash(previous_hash, timestamp_text, who, action)
    conn.execute("INSERT INTO audit(ts,who,action,prev_hash,hash) VALUES(?,?,?,?,?)",
                 (timestamp_text, who, action, previous_hash, new_hash))
    conn.commit()
    return new_hash

def verify(conn):
    expected_previous_hash = GENESIS
    for timestamp_text, who, action, stored_previous_hash, stored_hash in conn.execute(
            "SELECT ts,who,action,prev_hash,hash FROM audit ORDER BY id"):
        if (stored_previous_hash != expected_previous_hash
                or _hash(expected_previous_hash, timestamp_text, who, action) != stored_hash):
            return False
        expected_previous_hash = stored_hash
    return True

def all_rows(conn):
    cursor = conn.execute("SELECT ts,who,action,prev_hash,hash FROM audit ORDER BY id")
    column_names = ("ts", "who", "action", "prev_hash", "hash")
    return [dict(zip(column_names, audit_row, strict=True)) for audit_row in cursor]
