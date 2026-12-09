"""Append-only audit log. Each row stores the hash of the row before it,
so editing any old row breaks the chain and verify() returns False."""
import hashlib
import time

GENESIS = "0" * 64

def _hash(prev, ts, who, action):
    return hashlib.sha256(f"{prev}|{ts}|{who}|{action}".encode()).hexdigest()

def append(conn, who, action):
    row = conn.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    prev = row[0] if row else GENESIS
    ts = time.strftime("%Y-%m-%dT%H:%M:%S")
    h = _hash(prev, ts, who, action)
    conn.execute("INSERT INTO audit(ts,who,action,prev_hash,hash) VALUES(?,?,?,?,?)",
                 (ts, who, action, prev, h))
    conn.commit()
    return h

def verify(conn):
    prev = GENESIS
    for ts, who, action, p, h in conn.execute(
            "SELECT ts,who,action,prev_hash,hash FROM audit ORDER BY id"):
        if p != prev or _hash(prev, ts, who, action) != h:
            return False
        prev = h
    return True

def all_rows(conn):
    cur = conn.execute("SELECT ts,who,action,prev_hash,hash FROM audit ORDER BY id")
    return [dict(zip(("ts", "who", "action", "prev_hash", "hash"), r, strict=True)) for r in cur]
