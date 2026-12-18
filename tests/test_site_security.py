import http.client
import json

from mycelium import MyceliumDB
from mycelium_ext.connectors.http_api_server import HttpApiServer


def _call(api, method, path, token=None):
    connection = http.client.HTTPConnection(api.host, api.port, timeout=5)
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        connection.request(method, path, headers=headers)
        response = connection.getresponse()
        body = response.read().decode("utf-8")
        return response.status, body
    finally:
        connection.close()


def test_health_and_metrics_do_not_echo_the_token(tmp_path):
    path = tmp_path / "security.npz"
    db = MyceliumDB(path, dim=4, compact=False, auto_flush=False, log=False)
    db.put("a", [0.0, 0.0, 0.0, 0.0])
    db.flush()
    db.close()
    db = MyceliumDB.open(path, readonly=True)
    token = "site-token-do-not-echo"
    api = HttpApiServer(db, token=token)
    api.start()
    try:
        status, health = _call(api, "GET", "/health", token)
        assert status == 200
        assert token not in health
        assert json.loads(health)["scope"] == "admin"

        status, metrics = _call(api, "GET", "/v1/metrics", token)
        assert status == 200
        assert token not in metrics
        assert "mycelium_" in metrics
    finally:
        api.stop()
        db.close()
