"""Stop endpoint and parallel requests against the FastAPI app (no hardware needed)."""

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app import audit
from app.main import create_app


def make_client(tmp_path, file_name="api.db", **client_options):
    return TestClient(create_app(str(tmp_path / file_name)), **client_options)


def test_stopping_a_running_dose_marks_it_stopped_and_audits_it(tmp_path):
    client = make_client(tmp_path)                     # default valve driver: mock
    dose_id = client.post("/api/dose/propose", json={"zone": 7, "now_pct": 20}).json()["dose_id"]
    assert client.post(f"/api/dose/{dose_id}/approve", json={"who": "farmer"}).json()["status"] == "running"

    stop_response = client.post(f"/api/dose/{dose_id}/stop", json={"who": "farmer"})

    assert stop_response.status_code == 200
    stop_result = stop_response.json()
    assert stop_result["status"] == "stopped" and stop_result["previous_status"] == "running"
    assert stop_result["valve_closed_confirmed"] is True
    assert client.get("/api/valve/state").json()["valve"] == "closed"
    assert client.get("/api/state").json()["latest_dose"]["status"] == "stopped"
    audit_actions = [row["action"] for row in client.get("/api/audit").json()]
    assert any(action.startswith(f"Stopped dose {dose_id}") for action in audit_actions)
    assert client.get("/api/audit/verify").json()["chain_ok"]


def test_a_stopped_dose_can_never_be_approved_again(tmp_path):
    client = make_client(tmp_path)
    dose_id = client.post("/api/dose/propose", json={"zone": 7, "now_pct": 20}).json()["dose_id"]
    client.post(f"/api/dose/{dose_id}/stop", json={"who": "farmer"})

    assert client.post(f"/api/dose/{dose_id}/approve", json={"who": "farmer"}).status_code == 409
    sms_response = client.post("/api/sms/reply", json={"sender": "+910000000001", "text": "1", "dose_id": dose_id})
    assert sms_response.status_code == 409


def test_stopping_an_unknown_dose_gives_404(tmp_path):
    client = make_client(tmp_path)
    response = client.post("/api/dose/999/stop", json={"who": "farmer"})
    assert response.status_code == 404
    assert response.json()["detail"] == "dose not found"


def test_many_parallel_requests_never_fail(tmp_path):
    # The UI sends several requests at the same time. They all share one SQLite
    # connection, so without a lock one request can read another request's rows.
    client = make_client(tmp_path, raise_server_exceptions=False)
    database_connection = client.app.state.conn
    for entry_number in range(300):                    # a long audit log makes each read take longer
        audit.append(database_connection, "test", f"filler entry {entry_number}")

    def send_one_request(request_number):
        kind_of_request = request_number % 4
        if kind_of_request == 0:
            return client.get("/api/audit").status_code
        if kind_of_request == 1:
            return client.get("/api/audit/verify").status_code
        if kind_of_request == 2:
            return client.get("/api/sync/queue").status_code
        return client.post("/api/dose/propose", json={"zone": 1, "now_pct": 20}).status_code

    with ThreadPoolExecutor(max_workers=16) as thread_pool:
        status_codes = list(thread_pool.map(send_one_request, range(400)))

    assert status_codes.count(200) == len(status_codes), f"failed status codes: {set(status_codes) - {200}}"
    assert client.get("/api/audit/verify").json()["chain_ok"]
    proposed_count = database_connection.execute("SELECT COUNT(*) FROM doses").fetchone()[0]
    assert proposed_count == 100                       # every write landed exactly once


def test_signal_return_reports_the_pis_own_sms_and_sync_counts(tmp_path):
    client = make_client(tmp_path)
    dose_id = client.post("/api/dose/propose", json={"zone": 7, "now_pct": 20}).json()["dose_id"]
    client.post("/api/signal", json={"online": False})
    client.post(f"/api/dose/{dose_id}/approve", json={"who": "farmer"})
    waiting_items = client.get("/api/sync/queue").json()["pending"]

    back_online = client.post("/api/signal", json={"online": True}).json()

    assert back_online["sms_sent"] == 1                # exactly one SMS was waiting
    # Every waiting cloud item went out, plus the new "Sent 1 queued SMS" audit entry.
    assert back_online["sent"] == waiting_items + 1
    assert back_online["failed"] == 0 and back_online["still_waiting"] == 0
