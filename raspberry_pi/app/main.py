"""Sajag backend (runs on the Raspberry Pi).
Run from raspberry_pi/:   uvicorn app.main:app --reload
UI prototype:  http://127.0.0.1:8000/ui/ui-prototype.html     API docs:  /docs

Database file: raspberry_pi/data/sajag.db by default. Set the SAJAG_DB_PATH
environment variable to use a different file.

Demo mode: POST /api/demo/reset deletes doses, unsent SMS and the cloud sync
queue, so it only works when SAJAG_DEMO_MODE=1 is set (off by default)."""
import functools
import json
import math
import os
import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import audit, db, dosing, phase0, simulator, sms

DEFAULT_PHONE = "+910000000001"                          # change to a real test number
# KVK hard limits. These are CEILINGS: POST /api/kvk/cap may only lower the active cap
# below them, never raise it above. Override with the WATER_CAP_L / UREA_CAP_G
# environment variables (read when the app is created).
DEFAULT_WATER_CAP_LITRES = 350.0
DEFAULT_UREA_CAP_GRAMS = 90.0
CAP_UNITS = {"water": "L", "urea": "g"}
DOCS_DIR = Path(__file__).resolve().parents[2] / "docs"  # repo-root/docs
# The database path logic lives in app/db.py so data_logger.py uses exactly the same file.
DEFAULT_DATABASE_PATH = db.DEFAULT_DATABASE_PATH
# Sensors left out of GET /api/readings/latest because the API has no login yet (see TODO
# item 7): GPS gives the exact position of the farm to anyone on the same network.
SENSORS_HIDDEN_UNTIL_LOGIN = frozenset({"gps"})
SYNC_KINDS = ("scan", "dose", "audit")


# ---------------- cloud_sync_queue helpers: save locally first, upload when possible
def enqueue_sync(conn, kind, payload, now=None):
    now = time.time() if now is None else now
    cursor = conn.execute("INSERT INTO cloud_sync_queue(kind,payload,next_try,created_ts) VALUES(?,?,?,?)",
                          (kind, json.dumps(payload), now, now))
    conn.commit()
    return cursor.lastrowid

def flush_sync(conn, send, now=None, base=1, cap=3600):
    """Try every due item. A failure waits 1 s, 2 s, 4 s ... (max 1 hour) before the next try."""
    now = time.time() if now is None else now
    rows = conn.execute("SELECT id,kind,payload,attempts FROM cloud_sync_queue "
                        "WHERE status='PENDING' AND next_try<=? ORDER BY id", (now,)).fetchall()
    sent = failed = 0
    for queue_item_id, kind, payload, attempts in rows:
        try:
            send(kind, json.loads(payload))
            conn.execute("UPDATE cloud_sync_queue SET status='DONE' WHERE id=?", (queue_item_id,))
            sent += 1
        except Exception:
            attempts += 1
            conn.execute("UPDATE cloud_sync_queue SET attempts=?, next_try=? WHERE id=?",
                         (attempts, now + min(cap, base * 2 ** (attempts - 1)), queue_item_id))
            failed += 1
    conn.commit()
    return {"sent": sent, "failed": failed}

def sync_queue_rows(conn, status=None):
    query = "SELECT id,kind,payload,status,attempts,next_try,created_ts FROM cloud_sync_queue"
    rows = conn.execute(query + (" WHERE status=?" if status else "") + " ORDER BY id",
                        (status,) if status else ()).fetchall()
    column_names = ("id", "kind", "payload", "status", "attempts", "next_try", "created_ts")
    return [dict(zip(column_names, queue_row, strict=True)) for queue_row in rows]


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
class CapIn(BaseModel):
    kind: str                            # "water" | "urea"
    cap: float
class AdjustIn(BaseModel):
    amount: float
    who: str = "kvk"
class StopIn(BaseModel):
    who: str = "farmer"


def cap_maximum_from_environment(variable_name, default_value):
    """Read a hard cap ceiling from the environment. It must be a finite number above 0,
    otherwise the app refuses to start rather than run without a safe limit."""
    text_value = os.getenv(variable_name)
    maximum = default_value if text_value is None else float(text_value)
    if not math.isfinite(maximum) or maximum <= 0:
        raise ValueError(f"{variable_name} must be a finite number above 0, got {text_value!r}")
    return maximum


def database_path_from_environment():
    """SAJAG_DB_PATH if it is set, otherwise raspberry_pi/data/sajag.db (see app/db.py)."""
    return db.database_path_from_environment()


def create_app(db_path=None):
    """Build the app around one SQLite file. Tests pass a file inside pytest's tmp_path;
    with no argument the path comes from database_path_from_environment()."""
    if db_path is None:
        db_path = database_path_from_environment()
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)   # e.g. creates raspberry_pi/data/
    app = FastAPI(title="Sajag AgroGuard")
    # TODO(security): before ANY real pump or valve is connected:
    #   1. Add authentication to the dose-approval endpoints (POST /api/dose/propose,
    #      POST /api/dose/{dose_id}/approve and POST /api/sms/reply). Today anyone who
    #      can reach the Pi on the network can approve a dose.
    #   2. Replace allow_origins=["*"] with a short list of the dashboard's own
    #      addresses, so other websites cannot send requests from a farmer's browser.
    #   3. Stop trusting the "sender" number sent to POST /api/sms/reply. Anyone on the
    #      network can type a whitelisted number and approve a dose. Real SMS replies
    #      should come only from the modem code on the Pi (for example an internal-only
    #      route or a shared secret), never from a number the caller supplies.
    #   4. Stop trusting "who" in POST /api/dose/{dose_id}/approve. The audit log should
    #      record the logged-in user, not a name typed into the request body.
    #   5. Protect POST /api/signal and the /api/sync/* endpoints too: today anyone can
    #      switch the app online/offline or add items to the cloud sync queue.
    #   6. Protect the KVK and demo endpoints added on Day 2:
    #      - POST /api/kvk/cap: anyone can LOWER a cap (raising above the maximum is
    #        already refused), which would block every approval. Only a KVK login
    #        should be able to change caps.
    #      - POST /api/dose/{dose_id}/adjust: anyone can lower a dose, and its "who" is
    #        caller-supplied, so the audit log can name someone who never acted.
    #      - POST /api/demo/reset: wipes doses, unsent SMS and the sync queue. Already
    #        refused unless SAJAG_DEMO_MODE=1; must stay off on a real farm.
    #      - GET /api/state: shows the online status, caps and latest dose to anyone.
    #   7. GET /api/readings/latest shows the latest real sensor readings to anyone on the
    #      network. GPS is left out (SENSORS_HIDDEN_UNTIL_LOGIN) because it gives the field's
    #      exact position; the other sensors are still visible to everyone.
    #   8. POST /api/dose/{dose_id}/stop: anyone on the network can stop a dose (stopping is
    #      the safe direction, but it could still cancel a farmer's irrigation), and its
    #      "who" is caller-supplied, so the audit log can name someone who never acted.
    # Fine for the simulator and the mock SMS gateway; NOT safe with real hardware.
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    conn = db.connect(db_path)
    # One SQLite connection is shared by every request, and FastAPI runs requests in
    # parallel threads. Without this lock, one request could read rows that belong to
    # another request's query (we saw an HTTP 500 in the UI check), or two approvals
    # could both pass the "still proposed?" check. RLock lets a locked endpoint call
    # helpers that also touch the database.
    database_lock = threading.RLock()

    def one_request_at_a_time(endpoint_function):
        """Decorator: run the whole endpoint while holding database_lock."""
        @functools.wraps(endpoint_function)       # keeps the signature FastAPI reads
        def endpoint_holding_the_lock(*arguments, **keyword_arguments):
            with database_lock:
                return endpoint_function(*arguments, **keyword_arguments)
        return endpoint_holding_the_lock

    conn.execute("INSERT OR IGNORE INTO whitelist VALUES(?,?)", (DEFAULT_PHONE, "Demo farm"))
    conn.commit()
    gateway = sms.MockSMSGateway()
    cap_maximums = {"water": cap_maximum_from_environment("WATER_CAP_L", DEFAULT_WATER_CAP_LITRES),
                    "urea": cap_maximum_from_environment("UREA_CAP_G", DEFAULT_UREA_CAP_GRAMS)}
    state = {"online": True, "water_cap": cap_maximums["water"], "urea_cap": cap_maximums["urea"]}
    # Load caps the KVK lowered earlier. A saved value is never allowed above today's
    # maximum (in case WATER_CAP_L / UREA_CAP_G were lowered since), and a damaged
    # value (not a finite number above 0) is ignored in favour of the maximum.
    for saved_kind, saved_cap in conn.execute("SELECT kind, cap FROM kvk_caps"):
        if saved_kind in cap_maximums and math.isfinite(saved_cap) and saved_cap > 0:
            state[f"{saved_kind}_cap"] = min(saved_cap, cap_maximums[saved_kind])

    def save_cap(cap_kind, cap_value):
        conn.execute("INSERT INTO kvk_caps(kind, cap) VALUES(?, ?) "
                     "ON CONFLICT(kind) DO UPDATE SET cap = excluded.cap", (cap_kind, cap_value))
        conn.commit()
    cloud = []                                   # stands in for the real cloud server
    app.state.conn, app.state.gateway, app.state.cloud = conn, gateway, cloud

    def cloud_send(kind, payload):
        if not state["online"]:
            raise ConnectionError("no signal")
        cloud.append((kind, payload))

    def audited(who, action):
        audit_hash = audit.append(conn, who, action)
        enqueue_sync(conn, "audit", {"who": who, "action": action, "hash": audit_hash})
        if state["online"]:
            flush_sync(conn, cloud_send)
        return audit_hash

    def flush():
        """Send queued SMS, then queued cloud items. Runs when signal returns.

        Returns the Pi's own counts so the UI can say "1 SMS sent, 2 items synced".
        Writing the "Sent N queued SMS" audit entry already uploads the queue (audited()
        flushes when online), so "sent" counts every item uploaded during this whole call,
        not only the ones the last flush_sync() happened to send."""
        pending_ids_before = {queue_row[0] for queue_row in
                              conn.execute("SELECT id FROM cloud_sync_queue WHERE status='PENDING'")}
        newest_id_before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM cloud_sync_queue").fetchone()[0]
        rows = conn.execute("SELECT id,to_number,body FROM sms_outbox WHERE status='PENDING'").fetchall()
        for sms_id, to_number, body in rows:
            gateway.send(to_number, body)
            conn.execute("UPDATE sms_outbox SET status='SENT' WHERE id=?", (sms_id,))
        conn.commit()
        if rows:
            audited("system", f"Sent {len(rows)} queued SMS after signal returned")
        last_flush_result = flush_sync(conn, cloud_send)
        lowest_id_to_check = min(pending_ids_before, default=newest_id_before + 1)
        items_uploaded = sum(
            1 for (queue_item_id,) in conn.execute(
                "SELECT id FROM cloud_sync_queue WHERE status='DONE' AND id >= ?", (lowest_id_to_check,))
            if queue_item_id in pending_ids_before or queue_item_id > newest_id_before)
        still_waiting = conn.execute("SELECT COUNT(*) FROM cloud_sync_queue WHERE status='PENDING'").fetchone()[0]
        return {"sms_sent": len(rows), "sent": items_uploaded, "failed": last_flush_result["failed"],
                "still_waiting": still_waiting}

    def active_cap_for(dose_kind):
        """The cap that applies to a dose kind ("water" or "urea"). An unknown kind gets
        no cap at all, so it can never be approved (see approve())."""
        if dose_kind not in cap_maximums:
            return None
        return min(state[f"{dose_kind}_cap"], cap_maximums[dose_kind])

    def propose_water_dose(zone, now_pct):
        """Work out a water dose from the zone's soil moisture, keep it under the active cap,
        save it as "proposed" and audit it. Used by POST /api/dose/propose and the demo reset."""
        litres = dosing.water_litres(30, now_pct, 0.30, 10)
        final, capped = dosing.enforce_cap(litres, state["water_cap"])
        cursor = conn.execute("INSERT INTO doses(zone,kind,amount,unit,cap,was_capped) VALUES(?,?,?,?,?,?)",
                              (zone, "water", final, "L", state["water_cap"], int(capped)))
        conn.commit()
        audited("system", f"Proposed {final:.0f} L water, zone {zone}" + (" (capped)" if capped else ""))
        return {"dose_id": cursor.lastrowid, "zone": zone, "litres": round(final, 1), "capped": capped,
                "cap": state["water_cap"], "valve_minutes": round(dosing.valve_minutes(final, 55, 4), 1)}

    def approve(dose_id, who):
        dose_row = conn.execute("SELECT status,zone,amount,unit,kind FROM doses WHERE id=?", (dose_id,)).fetchone()
        if not dose_row:
            raise HTTPException(404, "dose not found")
        dose_status, zone, amount, unit, dose_kind = dose_row
        if dose_status != "proposed":
            raise HTTPException(409, f"dose is already {dose_status}")
        # Every approval path (app button and SMS "Reply 1") comes through here, so this
        # one check covers both. Water doses use the water cap, urea doses the urea cap.
        # (There is no urea proposal endpoint yet; urea doses only appear if added later.)
        active_cap = active_cap_for(dose_kind)
        if active_cap is None:
            audited(who, f"BLOCKED dose {dose_id}: unknown dose kind {dose_kind!r} has no KVK cap")
            raise HTTPException(409, f"dose kind {dose_kind!r} has no KVK cap, so it cannot be approved")
        if not math.isfinite(amount) or amount > active_cap:
            audited(who, f"BLOCKED dose {dose_id}: {amount:.0f} {unit} exceeds KVK cap {active_cap:.0f} {unit}")
            raise HTTPException(409, f"dose {amount:.0f} {unit} exceeds KVK cap {active_cap:.0f} {unit}")
        conn.execute("UPDATE doses SET status='approved' WHERE id=?", (dose_id,))
        conn.execute("INSERT INTO sms_outbox(to_number,body) VALUES(?,?)",
                     (DEFAULT_PHONE, f"Sajag: approved {amount:.0f} {unit} for zone {zone}."))
        conn.commit()
        enqueue_sync(conn, "dose", {"dose": dose_id, "zone": zone, "amount": amount, "unit": unit})
        audited(who, f"Approved dose {dose_id}: {amount:.0f} {unit}, zone {zone}")
        if state["online"]:
            flush()
        return {"status": "approved", "sms": "sent" if state["online"] else "PENDING (offline)"}

    # ---------------- basics
    @app.get("/health")
    @one_request_at_a_time
    def health(): return {"ok": True, "online": state["online"]}

    @app.get("/api/field")
    @one_request_at_a_time
    def field(): return simulator.make_field()

    @app.get("/api/readings/latest")
    @one_request_at_a_time
    def latest_readings():
        """Newest REAL reading per sensor, as saved by data_logger.py. Simulated rows are
        never returned here, and an empty object means nothing real has been logged yet.
        GPS is still saved in the database but not shown here until login exists."""
        return {sensor_name: reading for sensor_name, reading in db.latest_real_sensor_readings(conn).items()
                if sensor_name not in SENSORS_HIDDEN_UNTIL_LOGIN}

    @app.get("/api/crops")
    @one_request_at_a_time
    def crops(ph: float, ec: float): return phase0.rank_crops(ph, ec)

    @app.post("/api/signal")
    @one_request_at_a_time
    def signal(signal_update: Signal):
        state["online"] = signal_update.online
        return {"online": signal_update.online, **(flush() if signal_update.online else {})}

    # ---------------- doses and SMS
    # TODO(security): these endpoints need authentication before a real pump or valve
    # is connected (see the TODO at the top of create_app).
    @app.post("/api/dose/propose")
    @one_request_at_a_time
    def propose(proposal: Propose): return propose_water_dose(proposal.zone, proposal.now_pct)

    @app.post("/api/dose/{dose_id}/approve")
    @one_request_at_a_time
    def approve_ep(dose_id: int, approval: Approve): return approve(dose_id, approval.who)

    @app.post("/api/dose/{dose_id}/stop")
    @one_request_at_a_time
    def stop_dose(dose_id: int, stop_request: StopIn):
        """Mark a dose stopped, from any status, and audit it. Stopping must always be
        possible, so it is never refused for a dose that exists; a stopped dose can never
        be approved afterwards (approve() only accepts "proposed")."""
        dose_row = conn.execute("SELECT status,zone,amount,unit FROM doses WHERE id=?", (dose_id,)).fetchone()
        if not dose_row:
            raise HTTPException(404, "dose not found")
        previous_status, zone, amount, unit = dose_row
        # TODO(valve): when a UnoValveController (sensors/uno_valve_control.py) is
        # configured, send the real STOP here BEFORE marking the dose stopped, and return
        # the Uno's reply. If the Uno does not answer, still mark it stopped but report the
        # error, so the farmer knows to close the valve by hand. No valve is connected yet,
        # so nothing is sent to any hardware today.
        conn.execute("UPDATE doses SET status='stopped' WHERE id=?", (dose_id,))
        conn.commit()
        audited(stop_request.who, f"Stopped dose {dose_id}: {amount:.0f} {unit}, zone {zone} (was {previous_status})")
        return {"dose_id": dose_id, "status": "stopped", "previous_status": previous_status,
                "valve_command": "not sent: no valve is connected yet"}

    @app.post("/api/kvk/cap")
    @one_request_at_a_time
    def set_kvk_cap(cap_update: CapIn):
        """The KVK may LOWER the active cap (anything above 0 up to the hard maximum).
        It can never raise it above the maximum. Refused changes are audited too."""
        if cap_update.kind not in cap_maximums:
            audited("kvk", f"REFUSED cap change: unknown kind {cap_update.kind!r}")
            raise HTTPException(422, f"kind must be one of {tuple(cap_maximums)}")
        maximum = cap_maximums[cap_update.kind]
        unit = CAP_UNITS[cap_update.kind]
        if not math.isfinite(cap_update.cap) or cap_update.cap <= 0 or cap_update.cap > maximum:
            audited("kvk", f"REFUSED {cap_update.kind} cap change to {cap_update.cap!r} {unit}: "
                           f"must be above 0 and at most {maximum:.0f} {unit}")
            raise HTTPException(422, f"{cap_update.kind} cap must be above 0 and at most {maximum:.0f} {unit}")
        state[f"{cap_update.kind}_cap"] = float(cap_update.cap)
        save_cap(cap_update.kind, float(cap_update.cap))
        audited("kvk", f"Set {cap_update.kind} cap to {cap_update.cap:.0f} {unit}")
        return {"water_cap": state["water_cap"], "urea_cap": state["urea_cap"]}

    @app.post("/api/dose/{dose_id}/adjust")
    @one_request_at_a_time
    def adjust_dose(dose_id: int, adjustment: AdjustIn):
        dose_row = conn.execute("SELECT status,zone,amount,unit,kind FROM doses WHERE id=?", (dose_id,)).fetchone()
        if not dose_row:
            raise HTTPException(404, "dose not found")
        dose_status, zone, amount, unit, dose_kind = dose_row
        if dose_status != "proposed":
            raise HTTPException(409, f"dose is already {dose_status}")
        active_cap = active_cap_for(dose_kind)
        if (active_cap is None or not math.isfinite(adjustment.amount) or adjustment.amount <= 0
                or adjustment.amount > amount or adjustment.amount > active_cap):
            raise HTTPException(422, "KVK can only lower a dose within the active cap")
        conn.execute("UPDATE doses SET amount=?, cap=?, was_capped=0 WHERE id=?",
                     (adjustment.amount, active_cap, dose_id))
        conn.commit()
        audited(adjustment.who, f"Lowered dose {dose_id} to {adjustment.amount:.0f} {unit}, zone {zone}")
        return {"dose_id": dose_id, "litres": round(adjustment.amount, 1), "cap": active_cap,
                "valve_minutes": round(dosing.valve_minutes(adjustment.amount, 55, 4), 1)}

    @app.get("/api/state")
    @one_request_at_a_time
    def ui_state():
        latest = conn.execute("SELECT id,zone,amount,unit,cap,status FROM doses ORDER BY id DESC LIMIT 1").fetchone()
        latest_dose = (dict(zip(("id", "zone", "amount", "unit", "cap", "status"), latest, strict=True))
                       if latest else None)
        return {"online": state["online"], "water_cap": state["water_cap"],
                "urea_cap": state["urea_cap"], "latest_dose": latest_dose}

    @app.post("/api/demo/reset")
    @one_request_at_a_time
    def demo_reset():
        """Wipes doses, unsent SMS and the cloud sync queue, so it is refused (HTTP 403)
        unless SAJAG_DEMO_MODE=1. Checked on every call, not only at start-up.
        The audit log is never wiped (its triggers forbid it)."""
        if os.getenv("SAJAG_DEMO_MODE") != "1":
            audited("system", "REFUSED demo reset: demo mode is off (set SAJAG_DEMO_MODE=1)")
            raise HTTPException(403, "Demo reset is only allowed in demo mode (SAJAG_DEMO_MODE=1)")
        state["online"] = True
        state["water_cap"] = cap_maximums["water"]
        state["urea_cap"] = cap_maximums["urea"]
        save_cap("water", cap_maximums["water"])
        save_cap("urea", cap_maximums["urea"])
        conn.execute("DELETE FROM doses")
        conn.execute("DELETE FROM sms_outbox")
        conn.execute("DELETE FROM cloud_sync_queue")
        cloud.clear()
        conn.commit()
        audited("system", "Demo state reset (demo mode): doses, unsent SMS and sync queue cleared")
        # Start again from the same field data the Map shows: propose water for the driest zone.
        driest_zone = min(simulator.make_field(), key=lambda zone_data: zone_data["moisture_pct"])
        fresh_dose = propose_water_dose(driest_zone["zone"], driest_zone["moisture_pct"])
        return {"ok": True, "dose_id": fresh_dose["dose_id"], "zone": fresh_dose["zone"]}

    @app.post("/api/sms/reply")
    @one_request_at_a_time
    def reply(sms_reply: Reply):
        whitelist_numbers = [whitelist_row[0] for whitelist_row in conn.execute("SELECT number FROM whitelist")]
        verdict = sms.interpret_reply(sms_reply.sender, sms_reply.text, whitelist_numbers)
        audited("sms", f"Reply '{sms_reply.text}' from {sms_reply.sender} -> {verdict}")
        if verdict == "approve":
            return approve(sms_reply.dose_id, f"sms:{sms_reply.sender}")
        return {"result": verdict}

    # ---------------- Phase 0 soil modules
    @app.post("/api/soil/icar-score")
    @one_request_at_a_time
    def icar(soil_sample: IcarIn):
        try:
            score_result = phase0.score_icar_soil_type(soil_sample.ph, soil_sample.ec, soil_sample.organic_carbon,
                                                       soil_sample.colour, soil_sample.texture, soil_sample.threshold)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        enqueue_sync(conn, "scan", {"kind": "icar-score", "result": score_result["result"],
                                    "confidence": score_result["confidence"]})
        return score_result

    @app.post("/api/soil/jar-test")
    @one_request_at_a_time
    def jar(jar_test: JarIn):
        drain_points = ([tuple(drain_point) for drain_point in jar_test.drain_curve]
                        if jar_test.drain_curve else None)
        try:
            jar_result = phase0.analyze_jar_and_draindown(jar_test.sand_mm, jar_test.silt_mm, jar_test.clay_mm,
                                                          drain_points)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        enqueue_sync(conn, "scan", {"kind": "jar-test", **jar_result})
        return jar_result

    @app.post("/api/soil/calibrate")
    @one_request_at_a_time
    def calibrate(calibration_request: CalIn):
        calibrated_readings = phase0.calibrate_with_kvk(calibration_request.readings, calibration_request.factors)
        response = {"calibrated": calibrated_readings,
                    "applied": [parameter_name for parameter_name in calibration_request.readings
                                if parameter_name in calibration_request.factors]}
        if calibration_request.ec is not None and "ph" in calibrated_readings:   # calibrate FIRST, then score crops
            response["top_crops"] = phase0.rank_crops(calibrated_readings["ph"], calibration_request.ec)
        audited("kvk", f"Applied KVK calibration to {', '.join(response['applied']) or 'nothing'}")
        return response

    # ---------------- cloud sync
    @app.post("/api/sync/enqueue")
    @one_request_at_a_time
    def sync_enqueue(sync_item: EnqueueIn):
        if sync_item.kind not in SYNC_KINDS:
            raise HTTPException(422, f"kind must be one of {SYNC_KINDS}")
        return {"id": enqueue_sync(conn, sync_item.kind, sync_item.payload)}

    @app.post("/sync/flush")
    @app.post("/api/sync/flush")
    @one_request_at_a_time
    def sync_flush():
        if not state["online"]:
            return {"online": False, "sent": 0, "failed": 0, "note": "no signal; items stay queued"}
        return {"online": True, **flush()}

    @app.get("/api/sync/queue")
    @one_request_at_a_time
    def sync_queue(status: str | None = None):
        rows = sync_queue_rows(conn, status)
        pending = sum(queue_row["status"] == "PENDING" for queue_row in rows) if not status else len(rows)
        return {"online": state["online"], "pending": pending, "items": rows}

    # ---------------- audit
    @app.get("/api/audit")
    @one_request_at_a_time
    def audit_all(): return audit.all_rows(conn)

    @app.get("/api/audit/verify")
    @one_request_at_a_time
    def audit_verify(): return {"chain_ok": audit.verify(conn)}

    if DOCS_DIR.is_dir():                         # serve the UI prototype from the same address
        app.mount("/ui", StaticFiles(directory=str(DOCS_DIR)), name="ui")
    return app


def __getattr__(name):
    """Builds the module-level `app` the first time it is asked for (uvicorn's
    "app.main:app" does this), not when the module is imported. So importing
    create_app, as the tests do, never creates a database file."""
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
