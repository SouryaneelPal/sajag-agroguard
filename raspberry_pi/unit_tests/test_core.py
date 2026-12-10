import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import audit, db, dosing, phase0, simulator
from app.main import create_app


def test_dose_maths_match_the_proposal():
    assert round(dosing.water_litres(30, 20, 0.30, 10)) == 300
    assert round(dosing.valve_minutes(300, 55, 4)) == 82
    assert round(dosing.urea_grams(40, 10)) == 87

def test_cap_only_lowers():
    assert dosing.enforce_cap(500, 350) == (350, True)
    assert dosing.enforce_cap(200, 350) == (200, False)

def test_idw_exact_and_between():
    sample_points = [(0, 0, 6.0), (2, 0, 8.0)]
    assert phase0.idw(sample_points, 0, 0) == 6.0
    assert phase0.idw(sample_points, 1, 0) == pytest.approx(7.0)

def test_crop_veto_salty_soil_removes_maize():
    top = {crop_result["crop"]: crop_result for crop_result in phase0.rank_crops(6.5, 2.0, top=5)}
    assert top["Maize"]["vetoed"] and top["Maize"]["score"] == 0
    assert not top["Cotton"]["vetoed"]

def test_audit_chain_and_tamper_detection(tmp_path):
    database_connection = db.connect(str(tmp_path / "t.db"))
    audit.append(database_connection, "a", "one")
    audit.append(database_connection, "b", "two")
    assert audit.verify(database_connection)
    with pytest.raises(sqlite3.DatabaseError):          # triggers block edits
        database_connection.execute("UPDATE audit SET action='x' WHERE id=1")
    database_connection.execute("DROP TRIGGER audit_no_update")   # attacker removes the guard...
    database_connection.execute("UPDATE audit SET action='x' WHERE id=1")
    assert not audit.verify(database_connection)        # ...but the chain still breaks

def make(tmp_path): return TestClient(create_app(str(tmp_path / "api.db")))

def test_offline_approval_waits_then_sends(tmp_path):
    client = make(tmp_path)
    dose = client.post("/api/dose/propose", json={"zone": 7, "now_pct": 20}).json()
    assert dose["litres"] == 300 and not dose["capped"]
    client.post("/api/signal", json={"online": False})
    approval = client.post(f"/api/dose/{dose['dose_id']}/approve", json={"who": "farmer"}).json()
    assert approval["sms"].startswith("PENDING")
    client.post("/api/signal", json={"online": True})
    assert len(client.app.state.gateway.sent) == 1
    assert client.get("/api/audit/verify").json()["chain_ok"]

def test_unknown_number_cannot_approve(tmp_path):
    client = make(tmp_path)
    dose_id = client.post("/api/dose/propose", json={"zone": 7, "now_pct": 20}).json()["dose_id"]
    bad = client.post("/api/sms/reply", json={"sender": "+919000000000", "text": "1", "dose_id": dose_id}).json()
    assert bad["result"] == "ignored"
    good = client.post("/api/sms/reply",
                       json={"sender": "+91 0000000001".replace(" ", ""), "text": "1", "dose_id": dose_id})
    assert good.json()["status"] == "running"     # approved, and the (mock) valve opened

def test_dose_over_cap_is_clamped(tmp_path):
    client = make(tmp_path)
    dose = client.post("/api/dose/propose", json={"zone": 1, "now_pct": -20}).json()   # absurdly dry
    assert dose["capped"] and dose["litres"] == 350


def test_icar_soil_clear_match_and_kvk_conflict(tmp_path):
    client = TestClient(create_app(str(tmp_path / "icar.db")))

    # Clear Black/Regur soil profile
    ok = client.post("/api/soil/icar-score", json={
        "ph": 7.8, "ec": 0.8, "organic_carbon": 0.6,
        "colour": "very_dark", "texture": "Clayey",
    }).json()
    assert ok["result"] == "Black/Regur"
    assert ok["conflict"] is False

    # Chemistry fits Black/Regur, but colour/texture fit Laterite -> escalates to KVK
    uncertain = client.post("/api/soil/icar-score", json={
        "ph": 7.8, "ec": 0.8, "organic_carbon": 0.6,
        "colour": "dark_red", "texture": "Sandy",
    }).json()
    assert uncertain["result"] == "Check with KVK"
    assert uncertain["conflict"] is True


def test_jar_and_draindown_texture_and_advice(tmp_path):
    client = TestClient(create_app(str(tmp_path / "jar.db")))
    result = client.post("/api/soil/jar-test", json={
        "sand_mm": 40, "silt_mm": 40, "clay_mm": 20,
        "drain_curve": [[0, 40.0], [48, 20.0]],
    }).json()
    assert result["sand_pct"] == 40.0
    assert result["silt_pct"] == 40.0
    assert result["clay_pct"] == 20.0
    assert result["usda_class"] == "Loam"
    assert result["drain_class"] == "Loamy"
    assert result["complete_48h"] is True
    assert result["jar_and_drain_agree"] is True
    assert "retention_advice" in result


def test_kvk_calibration_adjusts_before_crop_scoring(tmp_path):
    client = TestClient(create_app(str(tmp_path / "cal.db")))
    # Raw pH 5.1 vetoes Groundnut (limit_lo=5.2), but +1.2 KVK offset shifts it to 6.3
    result = client.post("/api/soil/calibrate", json={
        "readings": {"ph": 5.1, "N": 210},
        "factors": {"ph": {"slope": 1.0, "offset": 1.2}},
        "ec": 0.5,
    }).json()
    assert result["calibrated"]["ph"] == 6.3
    assert result["calibrated"]["N"] == 210
    groundnut = next(crop_result for crop_result in result["top_crops"] if crop_result["crop"] == "Groundnut")
    assert groundnut["vetoed"] is False
    assert groundnut["score"] == 1.0


def test_cloud_sync_queue_persists_offline_and_flushes(tmp_path):
    app = create_app(str(tmp_path / "sync.db"))
    client = TestClient(app)

    # Go offline and log a scan + a dose proposal
    client.post("/api/signal", json={"online": False})
    client.post("/api/soil/icar-score", json={
        "ph": 7.0, "ec": 0.5, "organic_carbon": 0.5,
        "colour": "grey_brown", "texture": "Loamy",
    })
    client.post("/api/dose/propose", json={"zone": 2, "now_pct": 18})

    queued = client.get("/api/sync/queue", params={"status": "PENDING"}).json()
    assert queued["pending"] >= 2

    # Manual flush while offline leaves items queued
    offline_flush = client.post("/sync/flush").json()
    assert offline_flush["online"] is False
    assert client.get("/api/sync/queue", params={"status": "PENDING"}).json()["pending"] >= 2

    # Signal returns -> queue drains to DONE and reaches cloud
    client.post("/api/signal", json={"online": True})
    assert client.get("/api/sync/queue", params={"status": "PENDING"}).json()["pending"] == 0
    assert len(app.state.cloud) >= 2


def test_ui_mount_and_cors_headers(tmp_path):
    client = TestClient(create_app(str(tmp_path / "ui.db")))
    ui_resp = client.get("/ui/ui-prototype.html", headers={"Origin": "http://localhost:3000"})
    assert ui_resp.status_code == 200
    assert ui_resp.headers.get("access-control-allow-origin") == "*"

def test_kvk_cap_blocks_approval_and_sms_until_lowered(tmp_path):
    client = TestClient(create_app(str(tmp_path / "kvk_cap.db")))
    dose_id = client.post("/api/dose/propose", json={"zone": 7, "now_pct": 20}).json()["dose_id"]

    # Lower KVK cap below 300 L -> both direct approve and SMS Reply 1 are hard-blocked
    cap_res = client.post("/api/kvk/cap", json={"kind": "water", "cap": 250}).json()
    assert cap_res["water_cap"] == 250.0
    assert client.post(f"/api/dose/{dose_id}/approve", json={"who": "farmer"}).status_code == 409
    sms_resp = client.post("/api/sms/reply", json={"sender": "+910000000001", "text": "1", "dose_id": dose_id})
    assert sms_resp.status_code == 409

    # KVK lowers dose to 250 L -> now fits within cap and approves cleanly
    adj = client.post(f"/api/dose/{dose_id}/adjust", json={"amount": 250, "who": "kvk"}).json()
    assert adj["litres"] == 250.0
    assert adj["valve_minutes"] == 68.2
    ok = client.post(f"/api/dose/{dose_id}/approve", json={"who": "farmer"}).json()
    assert ok["status"] == "running"
    assert client.get("/api/audit/verify").json()["chain_ok"]


def test_demo_reset_restores_cap_and_preserves_audit_chain(tmp_path, monkeypatch):
    monkeypatch.setenv("SAJAG_DEMO_MODE", "1")       # reset now only works in demo mode
    client = TestClient(create_app(str(tmp_path / "reset.db")))
    client.post("/api/kvk/cap", json={"kind": "water", "cap": 200})
    reset = client.post("/api/demo/reset").json()
    assert reset["ok"] is True
    assert client.get("/api/state").json()["water_cap"] == 350.0
    assert client.get("/api/audit/verify").json()["chain_ok"]


def test_kvk_cap_cannot_be_raised_above_the_maximum(tmp_path):
    client = TestClient(create_app(str(tmp_path / "cap_ceiling.db")))
    for refused_cap in (351, 9999, 0, -5):
        response = client.post("/api/kvk/cap", json={"kind": "water", "cap": refused_cap})
        assert response.status_code == 422
    for refused_text in ("NaN", "Infinity", "1e309"):
        response = client.post("/api/kvk/cap", content='{"kind": "water", "cap": ' + refused_text + "}",
                               headers={"Content-Type": "application/json"})
        assert response.status_code == 422
    assert client.post("/api/kvk/cap", json={"kind": "urea", "cap": 91}).status_code == 422
    assert client.post("/api/kvk/cap", json={"kind": "diesel", "cap": 5}).status_code == 422

    state = client.get("/api/state").json()
    assert state["water_cap"] == 350.0 and state["urea_cap"] == 90.0
    refused_entries = [row for row in client.get("/api/audit").json() if row["action"].startswith("REFUSED")]
    assert len(refused_entries) == 9
    assert client.post("/api/kvk/cap", json={"kind": "water", "cap": 350}).status_code == 200


def test_dose_above_the_maximum_can_never_be_approved(tmp_path):
    app = create_app(str(tmp_path / "over_max.db"))
    client = TestClient(app)
    capped = client.post("/api/dose/propose", json={"zone": 1, "now_pct": -1000}).json()
    assert capped["litres"] == 350 and capped["capped"]

    # Even a dose written straight into the database above the maximum is blocked,
    # through both the app button and SMS "Reply 1".
    for dose_kind, amount, unit in (("water", 400.0, "L"), ("urea", 120.0, "g")):
        cursor = app.state.conn.execute(
            "INSERT INTO doses(zone,kind,amount,unit,cap,was_capped) VALUES(?,?,?,?,?,?)",
            (2, dose_kind, amount, unit, 9999.0, 0))
        app.state.conn.commit()
        oversized_dose_id = cursor.lastrowid
        assert client.post(f"/api/dose/{oversized_dose_id}/approve", json={"who": "farmer"}).status_code == 409
        sms_response = client.post("/api/sms/reply",
                                   json={"sender": "+910000000001", "text": "1", "dose_id": oversized_dose_id})
        assert sms_response.status_code == 409
    assert client.get("/api/audit/verify").json()["chain_ok"]


def test_lowered_cap_survives_a_restart(tmp_path, monkeypatch):
    database_path = str(tmp_path / "restart.db")
    first_client = TestClient(create_app(database_path))
    assert first_client.post("/api/kvk/cap", json={"kind": "water", "cap": 250}).status_code == 200
    assert first_client.post("/api/kvk/cap", json={"kind": "urea", "cap": 60}).status_code == 200

    restarted_client = TestClient(create_app(database_path))      # same database file, fresh app
    restarted_state = restarted_client.get("/api/state").json()
    assert restarted_state["water_cap"] == 250.0
    assert restarted_state["urea_cap"] == 60.0

    # A saved cap is never allowed above a maximum that has been lowered since.
    monkeypatch.setenv("WATER_CAP_L", "200")
    lowered_maximum_client = TestClient(create_app(database_path))
    assert lowered_maximum_client.get("/api/state").json()["water_cap"] == 200.0


def test_demo_reset_is_refused_when_demo_mode_is_off(tmp_path, monkeypatch):
    monkeypatch.delenv("SAJAG_DEMO_MODE", raising=False)
    app = create_app(str(tmp_path / "no_demo.db"))
    client = TestClient(app)
    dose_id = client.post("/api/dose/propose", json={"zone": 7, "now_pct": 20}).json()["dose_id"]

    response = client.post("/api/demo/reset")
    assert response.status_code == 403
    still_there = app.state.conn.execute("SELECT id FROM doses WHERE id=?", (dose_id,)).fetchone()
    assert still_there is not None                                  # nothing was deleted
    actions = [row["action"] for row in client.get("/api/audit").json()]
    assert any(action.startswith("REFUSED demo reset") for action in actions)


def test_demo_reset_works_in_demo_mode_and_is_audited(tmp_path, monkeypatch):
    monkeypatch.setenv("SAJAG_DEMO_MODE", "1")
    app = create_app(str(tmp_path / "demo.db"))
    client = TestClient(app)
    client.post("/api/dose/propose", json={"zone": 3, "now_pct": 20})
    client.post("/api/kvk/cap", json={"kind": "water", "cap": 200})

    reset = client.post("/api/demo/reset").json()
    assert reset["ok"] is True
    # The fresh demo dose is for the driest zone of the same field data the Map shows,
    # and its amount follows the normal dose maths and the (restored) 350 L cap.
    driest_zone = min(simulator.make_field(), key=lambda zone_data: zone_data["moisture_pct"])
    expected_litres, _ = dosing.enforce_cap(dosing.water_litres(30, driest_zone["moisture_pct"], 0.30, 10), 350.0)
    remaining_doses = app.state.conn.execute("SELECT id, zone, amount FROM doses").fetchall()
    assert remaining_doses == [(reset["dose_id"], driest_zone["zone"], expected_litres)]   # only the fresh demo dose
    assert reset["zone"] == driest_zone["zone"]
    actions = [row["action"] for row in client.get("/api/audit").json()]
    assert any(action.startswith("Demo state reset") for action in actions)
    assert client.get("/api/audit/verify").json()["chain_ok"]
