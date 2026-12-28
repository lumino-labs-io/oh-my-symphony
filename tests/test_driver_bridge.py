import pytest

from scripts.driver_bridge import action, project, route


def test_private_state():
    row = dict(
        identifier="T-1",
        title="Example",
        assignee={"email": "private"},
        state={"name": "Todo"},
    )
    data = project(
        dict(
            inventory={"issues": [row]},
            epic=dict(
                rev=2,
                body="private",
                messages=[dict(who="Driver", text="hello", raw="private")],
                github={"ci": "green", "reviews": "private"},
            ),
        )
    )
    assert "private" not in str(data)
    assert not data["issues"][0]["available"]
    assert data["epic"]["messages"][0]["text"] == "hello"


def test_routes():
    assert route("GET", "/control/state") == "/state"
    assert route("GET", "/control/artifact/T-2-abcd1234/history.json")
    for method, path in [
        ("POST", "state"),
        ("GET", "driver"),
        ("POST", "../stop"),
        ("GET", "artifact/../history.json"),
        ("GET", "artifact/T-2-abcd1234/log"),
    ]:
        assert not route(method, "/control/" + path)


def test_actions():
    valid = dict(op="deliver", rev=9, sha="f" * 40)
    assert action(valid) == valid
    for a in [
        {},
        dict(valid, sha="bad"),
        dict(valid, op="exec"),
        dict(valid, rev=True),
        dict(op="assign", rev=4, ticket="../x"),
        dict(op="answer", rev=4, text=" "),
    ]:
        with pytest.raises(ValueError):
            action(a)


def test_operator_boundary(tmp_path):
    import http.client
    import json
    import socket
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread
    from types import SimpleNamespace

    from scripts.driver_bridge import Handler, Server

    received = []

    class Local(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(
                (
                    self.path,
                    self.headers.get("Authorization"),
                    json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                )
            )
            self.send_response(409)
            self.end_headers()
            self.wfile.write(b'{"error":"Stale revision","sensitive":"secret"}')

    key = tmp_path / "key"
    key.write_text("local-only")
    path = str(tmp_path / "driver.sock")
    origin = "https://example.test"
    with (
        HTTPServer(("127.0.0.1", 0), Local) as upstream,
        Server(path, Handler) as bridge,
    ):
        bridge.config = SimpleNamespace(
            port=upstream.server_port, key=key, origin=origin
        )
        for server in (upstream, bridge):
            Thread(target=server.serve_forever, daemon=True).start()
        try:
            for domain, marker, code in [
                ("https://other.test", "1", 403),
                (origin, "0", 403),
                (origin, "1", 409),
            ]:
                with socket.socket(socket.AF_UNIX) as client:
                    client.settimeout(3)
                    client.connect(path)
                    conn = http.client.HTTPConnection("localhost")
                    conn.sock = client
                    conn.request(
                        "POST",
                        "/control/driver",
                        b'{"op":"approve","rev":5,"unexpected":"drop"}',
                        {
                            "Origin": domain,
                            "Content-Type": "application/json",
                            "X-Symphony-Action": marker,
                            "Authorization": "Basic ignored",
                        },
                    )
                    response = conn.getresponse()
                    assert response.status == code
                    assert json.load(response) == (
                        {"error": "Stale revision"} if code == 409 else {}
                    )
            assert received == [
                ("/driver", "Bearer local-only", {"op": "approve", "rev": 5})
            ]
        finally:
            bridge.shutdown()
            upstream.shutdown()
