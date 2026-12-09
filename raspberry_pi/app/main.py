"""Sajag backend (runs on the Raspberry Pi).
Run from raspberry_pi/:   uvicorn app.main:app --reload
UI prototype:  http://127.0.0.1:8000/ui/ui-prototype.html     API docs:  /docs"""
import json
import os
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import audit, db, dosing, phase0, simulator, sms

DEFAULT_PHONE = "+910000000001"                          # change to a real test number
WATER_CAP_L = float(os.getenv("WATER_CAP_L", "350"))     # KVK hard limit
DOCS_DIR = Path(__file__).resolve().parents[2] / "docs"  # repo-root/docs
SYNC_KINDS = ("scan", "dose", "audit")


# ---------------- cloud_sync_queue helpers: save locally first, upload when possible
def enqueue_sync(conn, kind, payload, now=None):
    now = time.time() if now is None else now
    cur = conn.execute("INSERT INTO cloud_sync_queue(kind,payload,next_try,created_ts) VALUES(?,?,?,?)",
                       (kind, json.dumps(payload), now, now))
    conn.commit()
    return cur.lastrowid

def flush_sync(conn, send, now=None, base=1, cap=3600):
    """Try every due item. A failure waits 1 s, 2 s, 4 s ... (max 1 hour) before the next try."""
    now = time.time() if now is None else now
    rows = conn.execute("SELECT id,kind,payload,attempts FROM cloud_sync_queue "
                        "WHERE status='PENDING' AND next_try<=? ORDER BY id", (now,)).fetchall()
    sent = failed = 0
    for rid, kind, payload, attempts in rows:
        try:
            send(kind, json.loads(payload))
            conn.execute("UPDATE cloud_sync_queue SET status='DONE' WHERE id=?", (rid,))
            sent += 1
        except Exception:
            attempts += 1
            conn.execute("UPDATE cloud_sync_queue SET attempts=?, next_try=? WHERE id=?",
                         (attempts, now + min(cap, base * 2 ** (attempts - 1)), rid))
            failed += 1
    conn.commit()
    return {"sent": sent, "failed": failed}

def sync_queue_rows(conn, status=None):
    q = "SELECT id,kind,payload,status,attempts,next_try,created_ts FROM cloud_sync_queue"
    rows = conn.execute(q + (" WHERE status=?" if status else "") + " ORDER BY id",
                        (status,) if status else ()).fetchall()
    columns = ("id", "kind", "payload", "status", "attempts", "next_try", "created_ts")
    return [dict(zip(columns, r, strict=True)) for r in rows]


class Propose(BaseModel):
    zone: int
    now_pct: float                       # current soil moisture %
class Approve(BaseModel):
    who: str = "farmer"
class Reply(BaseModel):
    sender: str
    text: str
    dose_id: int
class Signal(BaseModel):
    online: bool
class IcarIn(BaseModel):
    ph: float
    ec: float
    organic_carbon: float                # percent
    colour: str
    texture: str                         # Sandy | Loamy | Clayey
    threshold: float = 0.70
class JarIn(BaseModel):
    sand_mm: float
    silt_mm: float
    clay_mm: float
    drain_curve: list[list[float]] | None = None   # [[hours, moisture_pct], ...]
class CalIn(BaseModel):
    readings: dict[str, float]                      # e.g. {"ph": 6.1, "N": 210}
    factors: dict[str, dict[str, float]]            # e.g. {"ph": {"slope": 0.95, "offset": 0.3}}
    ec: float | None = None                         # add EC to also get crop ranking
class EnqueueIn(BaseModel):
    kind: str
    payload: dict


def create_app(db_path="sajag.db"):
    app = FastAPI(title="Sajag AgroGuard")
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    conn = db.connect(db_path)
    conn.execute("INSERT OR IGNORE INTO whitelist VALUES(?,?)", (DEFAULT_PHONE, "Demo farm"))
    conn.commit()
    gateway = sms.MockSMSGateway()
    state = {"online": True}
    cloud = []                                   # stands in for the real cloud server
    app.state.conn, app.state.gateway, app.state.cloud = conn, gateway, cloud

    def cloud_send(kind, payload):
        if not state["online"]:
            raise ConnectionError("no signal")
        cloud.append((kind, payload))

    def audited(who, action):
        h = audit.append(conn, who, action)
        enqueue_sync(conn, "audit", {"who": who, "action": action, "hash": h})
        if state["online"]:
            flush_sync(conn, cloud_send)
        return h

    def flush():
        """Send queued SMS, then queued cloud items. Runs when signal returns."""
        rows = conn.execute("SELECT id,to_number,body FROM sms_outbox WHERE status='PENDING'").fetchall()
        for i, to, body in rows:
            gateway.send(to, body)
            conn.execute("UPDATE sms_outbox SET status='SENT' WHERE id=?", (i,))
        conn.commit()
        if rows:
            audited("system", f"Sent {len(rows)} queued SMS after signal returned")
        return flush_sync(conn, cloud_send)

    def approve(dose_id, who):
        d = conn.execute("SELECT status,zone,amount,unit FROM doses WHERE id=?", (dose_id,)).fetchone()
        if not d:
            raise HTTPException(404, "dose not found")
        if d[0] != "proposed":
            raise HTTPException(409, f"dose is already {d[0]}")
        conn.execute("UPDATE doses SET status='approved' WHERE id=?", (dose_id,))
        conn.execute("INSERT INTO sms_outbox(to_number,body) VALUES(?,?)",
                     (DEFAULT_PHONE, f"Sajag: approved {d[2]:.0f} {d[3]} for zone {d[1]}."))
        conn.commit()
        enqueue_sync(conn, "dose", {"dose": dose_id, "zone": d[1], "amount": d[2], "unit": d[3]})
        audited(who, f"Approved dose {dose_id}: {d[2]:.0f} {d[3]}, zone {d[1]}")
        if state["online"]:
            flush()
        return {"status": "approved", "sms": "sent" if state["online"] else "PENDING (offline)"}

    # ---------------- basics
    @app.get("/health")
    def health(): return {"ok": True, "online": state["online"]}

    @app.get("/api/field")
    def field(): return simulator.make_field()

    @app.get("/api/crops")
    def crops(ph: float, ec: float): return phase0.rank_crops(ph, ec)

    @app.post("/api/signal")
    def signal(s: Signal):
        state["online"] = s.online
        return {"online": s.online, **(flush() if s.online else {})}

    # ---------------- doses and SMS
    @app.post("/api/dose/propose")
    def propose(p: Propose):
        litres = dosing.water_litres(30, p.now_pct, 0.30, 10)
        final, capped = dosing.enforce_cap(litres, WATER_CAP_L)
        cur = conn.execute("INSERT INTO doses(zone,kind,amount,unit,cap,was_capped) VALUES(?,?,?,?,?,?)",
                           (p.zone, "water", final, "L", WATER_CAP_L, int(capped)))
        conn.commit()
        audited("system", f"Proposed {final:.0f} L water, zone {p.zone}" + (" (capped)" if capped else ""))
        return {"dose_id": cur.lastrowid, "litres": round(final, 1), "capped": capped,
                "cap": WATER_CAP_L, "valve_minutes": round(dosing.valve_minutes(final, 55, 4), 1)}

    @app.post("/api/dose/{dose_id}/approve")
    def approve_ep(dose_id: int, a: Approve): return approve(dose_id, a.who)

    @app.post("/api/sms/reply")
    def reply(r: Reply):
        wl = [x[0] for x in conn.execute("SELECT number FROM whitelist")]
        verdict = sms.interpret_reply(r.sender, r.text, wl)
        audited("sms", f"Reply '{r.text}' from {r.sender} -> {verdict}")
        return approve(r.dose_id, f"sms:{r.sender}") if verdict == "approve" else {"result": verdict}

    # ---------------- Phase 0 soil modules
    @app.post("/api/soil/icar-score")
    def icar(i: IcarIn):
        try:
            res = phase0.score_icar_soil_type(i.ph, i.ec, i.organic_carbon, i.colour, i.texture, i.threshold)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        enqueue_sync(conn, "scan", {"kind": "icar-score", "result": res["result"], "confidence": res["confidence"]})
        return res

    @app.post("/api/soil/jar-test")
    def jar(j: JarIn):
        try:
            res = phase0.analyze_jar_and_draindown(j.sand_mm, j.silt_mm, j.clay_mm,
                                                   [tuple(p) for p in j.drain_curve] if j.drain_curve else None)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        enqueue_sync(conn, "scan", {"kind": "jar-test", **res})
        return res

    @app.post("/api/soil/calibrate")
    def calibrate(c: CalIn):
        cal = phase0.calibrate_with_kvk(c.readings, c.factors)
        out = {"calibrated": cal, "applied": [k for k in c.readings if k in c.factors]}
        if c.ec is not None and "ph" in cal:       # calibrate FIRST, then score crops
            out["top_crops"] = phase0.rank_crops(cal["ph"], c.ec)
        audited("kvk", f"Applied KVK calibration to {', '.join(out['applied']) or 'nothing'}")
        return out

    # ---------------- cloud sync
    @app.post("/api/sync/enqueue")
    def sync_enqueue(e: EnqueueIn):
        if e.kind not in SYNC_KINDS:
            raise HTTPException(422, f"kind must be one of {SYNC_KINDS}")
        return {"id": enqueue_sync(conn, e.kind, e.payload)}

    @app.post("/sync/flush")
    @app.post("/api/sync/flush")
    def sync_flush():
        if not state["online"]:
            return {"online": False, "sent": 0, "failed": 0, "note": "no signal; items stay queued"}
        return {"online": True, **flush()}

    @app.get("/api/sync/queue")
    def sync_queue(status: str | None = None):
        rows = sync_queue_rows(conn, status)
        pending = sum(r["status"] == "PENDING" for r in rows) if not status else len(rows)
        return {"online": state["online"], "pending": pending, "items": rows}

    # ---------------- audit
    @app.get("/api/audit")
    def audit_all(): return audit.all_rows(conn)

    @app.get("/api/audit/verify")
    def audit_verify(): return {"chain_ok": audit.verify(conn)}

    if DOCS_DIR.is_dir():                         # serve the UI prototype from the same address
        app.mount("/ui", StaticFiles(directory=str(DOCS_DIR)), name="ui")
    return app

app = create_app()
