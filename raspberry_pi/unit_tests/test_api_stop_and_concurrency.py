"""Parallel requests against the FastAPI app (no hardware needed)."""

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app import audit
from app.main import create_app


def make_client(tmp_path, file_name="api.db", **client_options):
    return TestClient(create_app(str(tmp_path / file_name)), **client_options)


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
