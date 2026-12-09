import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import audit, db, dosing, phase0
from app.main import create_app


def test_dose_maths_match_the_proposal():
    assert round(dosing.water_litres(30, 20, 0.30, 10)) == 300
    assert round(dosing.valve_minutes(300, 55, 4)) == 82
    assert round(dosing.urea_grams(40, 10)) == 87

def test_cap_only_lowers():
    assert dosing.enforce_cap(500, 350) == (350, True)
    assert dosing.enforce_cap(200, 350) == (200, False)

def test_idw_exact_and_between():
    pts = [(0, 0, 6.0), (2, 0, 8.0)]
    assert phase0.idw(pts, 0, 0) == 6.0
    assert phase0.idw(pts, 1, 0) == pytest.approx(7.0)

def test_crop_veto_salty_soil_removes_maize():
    top = {c["crop"]: c for c in phase0.rank_crops(6.5, 2.0, top=5)}
    assert top["Maize"]["vetoed"] and top["Maize"]["score"] == 0
    assert not top["Cotton"]["vetoed"]

def test_audit_chain_and_tamper_detection(tmp_path):
    c = db.connect(str(tmp_path / "t.db"))
    audit.append(c, "a", "one")
    audit.append(c, "b", "two")
    assert audit.verify(c)
    with pytest.raises(sqlite3.DatabaseError):          # triggers block edits
        c.execute("UPDATE audit SET action='x' WHERE id=1")
    c.execute("DROP TRIGGER audit_no_update")           # attacker removes the guard...
    c.execute("UPDATE audit SET action='x' WHERE id=1")
    assert not audit.verify(c)                          # ...but the chain still breaks

def make(tmp_path): return TestClient(create_app(str(tmp_path / "api.db")))

def test_offline_approval_waits_then_sends(tmp_path):
    c = make(tmp_path)
    dose = c.post("/api/dose/propose", json={"zone": 7, "now_pct": 20}).json()
    assert dose["litres"] == 300 and not dose["capped"]
    c.post("/api/signal", json={"online": False})
    r = c.post(f"/api/dose/{dose['dose_id']}/approve", json={"who": "farmer"}).json()
    assert r["sms"].startswith("PENDING")
    c.post("/api/signal", json={"online": True})
    assert len(c.app.state.gateway.sent) == 1
    assert c.get("/api/audit/verify").json()["chain_ok"]

def test_unknown_number_cannot_approve(tmp_path):
    c = make(tmp_path)
    d = c.post("/api/dose/propose", json={"zone": 7, "now_pct": 20}).json()["dose_id"]
    bad = c.post("/api/sms/reply", json={"sender": "+919000000000", "text": "1", "dose_id": d}).json()
    assert bad["result"] == "ignored"
    good = c.post("/api/sms/reply", json={"sender": "+91 0000000001".replace(" ", ""), "text": "1", "dose_id": d})
    assert good.json()["status"] == "approved"

def test_dose_over_cap_is_clamped(tmp_path):
    c = make(tmp_path)
    r = c.post("/api/dose/propose", json={"zone": 1, "now_pct": -20}).json()   # absurdly dry
    assert r["capped"] and r["litres"] == 350


def test_icar_soil_clear_match_and_kvk_conflict(tmp_path):
    c = TestClient(create_app(str(tmp_path / "icar.db")))

    # Clear Black/Regur soil profile
    ok = c.post("/api/soil/icar-score", json={
        "ph": 7.8, "ec": 0.8, "organic_carbon": 0.6,
        "colour": "very_dark", "texture": "Clayey",
    }).json()
    assert ok["result"] == "Black/Regur"
    assert ok["conflict"] is False

    # Chemistry fits Black/Regur, but colour/texture fit Laterite -> escalates to KVK
    uncertain = c.post("/api/soil/icar-score", json={
        "ph": 7.8, "ec": 0.8, "organic_carbon": 0.6,
        "colour": "dark_red", "texture": "Sandy",
    }).json()
    assert uncertain["result"] == "Check with KVK"
    assert uncertain["conflict"] is True


def test_jar_and_draindown_texture_and_advice(tmp_path):
    c = TestClient(create_app(str(tmp_path / "jar.db")))
    res = c.post("/api/soil/jar-test", json={
        "sand_mm": 40, "silt_mm": 40, "clay_mm": 20,
        "drain_curve": [[0, 40.0], [48, 20.0]],
    }).json()
    assert res["sand_pct"] == 40.0
    assert res["silt_pct"] == 40.0
    assert res["clay_pct"] == 20.0
    assert res["usda_class"] == "Loam"
    assert res["drain_class"] == "Loamy"
    assert res["complete_48h"] is True
    assert res["jar_and_drain_agree"] is True
    assert "retention_advice" in res


def test_kvk_calibration_adjusts_before_crop_scoring(tmp_path):
    c = TestClient(create_app(str(tmp_path / "cal.db")))
    # Raw pH 5.1 vetoes Groundnut (limit_lo=5.2), but +1.2 KVK offset shifts it to 6.3
    res = c.post("/api/soil/calibrate", json={
        "readings": {"ph": 5.1, "N": 210},
        "factors": {"ph": {"slope": 1.0, "offset": 1.2}},
        "ec": 0.5,
    }).json()
    assert res["calibrated"]["ph"] == 6.3
    assert res["calibrated"]["N"] == 210
    groundnut = next(r for r in res["top_crops"] if r["crop"] == "Groundnut")
    assert groundnut["vetoed"] is False
    assert groundnut["score"] == 1.0


def test_cloud_sync_queue_persists_offline_and_flushes(tmp_path):
    app = create_app(str(tmp_path / "sync.db"))
    c = TestClient(app)

    # Go offline and log a scan + a dose proposal
    c.post("/api/signal", json={"online": False})
    c.post("/api/soil/icar-score", json={
        "ph": 7.0, "ec": 0.5, "organic_carbon": 0.5,
        "colour": "grey_brown", "texture": "Loamy",
    })
    c.post("/api/dose/propose", json={"zone": 2, "now_pct": 18})

    queued = c.get("/api/sync/queue", params={"status": "PENDING"}).json()
    assert queued["pending"] >= 2

    # Manual flush while offline leaves items queued
    offline_flush = c.post("/sync/flush").json()
    assert offline_flush["online"] is False
    assert c.get("/api/sync/queue", params={"status": "PENDING"}).json()["pending"] >= 2

    # Signal returns -> queue drains to DONE and reaches cloud
    c.post("/api/signal", json={"online": True})
    assert c.get("/api/sync/queue", params={"status": "PENDING"}).json()["pending"] == 0
    assert len(app.state.cloud) >= 2


def test_ui_mount_and_cors_headers(tmp_path):
    c = TestClient(create_app(str(tmp_path / "ui.db")))
    ui_resp = c.get("/ui/ui-prototype.html", headers={"Origin": "http://localhost:3000"})
    assert ui_resp.status_code == 200
    assert ui_resp.headers.get("access-control-allow-origin") == "*"
