"""Operator-only adapter. Serve behind an authenticated TLS reverse proxy."""

import argparse
import http.client
import json
import os
import re
import socketserver
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ID = r"[A-Z][A-Z0-9]*-[0-9]+"
MEDIA = {
    "desktop.png": "image/png",
    "mobile.png": "image/png",
    "walkthrough.webm": "video/webm",
}


def route(method, path):
    if not path.startswith("/control/"):
        return None
    name = path[9:]
    if method == "GET" and (
        name == "state"
        or re.fullmatch(
            rf"artifact/{ID}-[0-9a-f]{{8}}/(?:history\.json|desktop\.png|mobile\.png|walkthrough\.webm)",
            name,
        )
    ):
        return "/" + name
    if method == "POST" and name in ("driver", "pause", "resume", "start", "stop"):
        return "/" + name


def fields(data, keys):
    return {k: data[k] for k in keys.split() if k in data}


def epic(d):
    result = fields(
        d,
        "id rev ticket title phase running blocked merged current done holds edges waves verified published pr media history stop",
    )
    for key, names in [
        ("messages", "who text at"),
        ("related", "identifier title"),
        ("workers", "id role title message"),
    ]:
        result[key] = [fields(i, names) for i in d.get(key, [])]
    result["github"] = fields(
        d.get("github") or {}, "state ci threads changes incomplete"
    )
    prior = d.get("prior") or {}
    result["sources"] = [fields(i, "url title") for i in prior.get("sources", [])]
    return result


def project(state):
    result = fields(state, "paused polling healthy")
    usage = state.get("usage") or {}
    result["windows"] = (
        [
            fields(w, "usedPercent windowDurationMins resetsAt")
            for w in usage.get("windows", [])
        ]
        if usage.get("ready")
        else []
    )
    result["epic"] = epic(state["epic"])
    result["issues"] = []
    for i in state["inventory"]["issues"]:
        status = i["state"]["name"]
        result["issues"].append(
            dict(
                fields(i, "identifier title priority description blockers score"),
                parent=(i.get("parent") or {}).get("identifier"),
                state=status,
                available=not i.get("assignee")
                and not i.get("delegate")
                and status != "In Review",
            )
        )
    return result


def action(data):
    if not isinstance(data, dict) or type(data.get("rev")) is not int:
        raise ValueError
    op = data.get("op")
    if (
        op
        not in "assign stop archive refresh_plan expand answer deliver reply feedback retry approve".split()
    ):
        raise ValueError
    out = fields(data, "op rev")
    if op in ("assign", "reply", "feedback", "answer"):
        msg = data.get("text", "")
        if (
            not isinstance(msg, str)
            or len(msg) > 6000
            or (op in ("reply", "answer") and not msg.strip())
        ):
            raise ValueError
        out["text"] = msg
    if op == "assign":
        children = data.get("children", [])
        if not isinstance(children, list) or not all(
            isinstance(k, str) and re.fullmatch(ID, k)
            for k in [data.get("ticket"), *children]
        ):
            raise ValueError
        out.update(ticket=data["ticket"], children=children)
    if op == "deliver":
        if not isinstance(data.get("sha"), str) or not re.fullmatch(
            "[a-f0-9]{40}", data["sha"]
        ):
            raise ValueError
        out["sha"] = data["sha"]
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, code, body=None, mime="application/json"):
        if mime == "application/json":
            body = json.dumps(body or {}).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def handle_request(self):
        config = self.server.config
        path = route(self.command, self.path)
        if not path:
            return self.respond(404)
        body = None
        if self.command == "POST":
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 32000:
                    return self.respond(413)
                raw = self.rfile.read(size)
            except ValueError:
                return self.respond(400)
            if (
                self.headers.get("Origin") != config.origin
                or self.headers.get("X-Symphony-Action") != "1"
                or self.headers.get_content_type() != "application/json"
            ):
                return self.respond(403)
            try:
                data = json.loads(raw)
                body = json.dumps(
                    action(data) if path == "/driver" else {}, ensure_ascii=False
                ).encode()
                if len(body) > 32000:
                    return self.respond(413)
            except (ValueError, RecursionError):
                return self.respond(400)
        conn = http.client.HTTPConnection("127.0.0.1", config.port, timeout=30)
        try:
            conn.request(
                self.command,
                path,
                body,
                {
                    "Authorization": "Bearer " + config.key.read_text().strip(),
                    "Content-Type": "application/json",
                },
            )
            res = conn.getresponse()
            if res.status == 409:
                return self.respond(409, {"error": json.load(res)["error"]})
            if res.status != 200:
                return self.respond(404 if res.status == 404 else 502)
            name = path.split("/")[-1]
            if name in MEDIA:
                return self.respond(200, res.read(), MEDIA[name])
            payload = json.load(res)
            self.respond(
                200, epic(payload) if name == "history.json" else project(payload)
            )
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            self.respond(502)
        finally:
            conn.close()

    do_GET = do_POST = handle_request


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", required=True)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    os.umask(0o117)
    if args.socket.is_socket():
        args.socket.unlink()
    with Server(str(args.socket), Handler) as server:
        server.config = args
        server.serve_forever()
