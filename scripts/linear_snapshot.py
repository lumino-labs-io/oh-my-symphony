"""Publish a read-only board from a local driver feed. Never forward the full feed."""

import argparse
import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


def iso(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat() if value else None


def project(state, name, workspace, now):
    inv = state["inventory"]
    epic = state.get("epic", {})
    issues = {i["identifier"]: i for i in inv["issues"]}
    live = {}
    workers = epic.get("workers", []) if epic.get("running") else []
    workers = workers + [
        dict(id=r["id"], title=r["title"], role=r.get("role"), message=r.get("message"))
        for r in state.get("runs", [])
        if r["state"] in ("starting", "running")
    ]
    for w in workers:
        k = w["id"]
        issues.setdefault(
            k,
            dict(identifier=k, title=w.get("title") or k, state=dict(name="Unlisted")),
        )
        live[k] = dict(
            status="running",
            agent_kind=w.get("role") or "Worker",
            started_at=iso(w.get("started")),
            updated_at=iso(w.get("updated")),
            last_message=(w.get("message") or "")[:1500],
        )
    rows = []
    for i in sorted(
        issues.values(),
        key=lambda i: (
            i["identifier"] not in live,
            i.get("priority") or 5,
            -(i.get("score") or 0),
            i["identifier"],
        ),
    ):
        k = i["identifier"]
        if not re.fullmatch("[A-Za-z0-9_-]+", k):
            raise ValueError("Invalid ticket")
        blockers = i.get("blockers", [])
        attention = None
        if epic.get("blocked") and k == (epic.get("current") or epic.get("ticket")):
            attention = dict(kind="driver_blocked", label="Driver blocked")
        elif blockers and k not in live and k not in epic.get("verified", []):
            attention = dict(kind="blocked_dependency", label="Dependencies")
        labels = ["Implementation reviewed"] if k in epic.get("verified", []) else []
        rows.append(
            dict(
                identifier=k,
                title=i["title"],
                state=i["state"]["name"],
                priority=i["priority"] - 1 if i.get("priority") else None,
                labels=labels,
                skills=[],
                request=(i.get("parent") or {}).get("identifier", ""),
                blocked_by=blockers,
                attention=attention,
                agent_kind=live.get(k, {}).get("agent_kind", ""),
                description=i.get("description") or "",
                url=f"https://linear.app/{workspace}/issue/{k}",
            )
        )
    cols = list(dict.fromkeys(r["state"] for r in rows))
    return dict(
        board=dict(
            name=name,
            tracker_kind="linear",
            read_only=True,
            components=dict(pm=False, chat=False, release=False),
            agent_kinds=[],
            generated_at=now,
            synced_at=inv["timestamp"],
        ),
        columns=[
            dict(name=k, terminal=False, description="", has_prompt=False)
            for k in sorted(
                cols,
                key=lambda k: (
                    {"Backlog": 0, "Todo": 1, "In Progress": 2, "In Review": 3}.get(
                        k, 4
                    ),
                    k,
                ),
            )
        ],
        issues=rows,
        live=live,
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--key", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--workspace", required=True)
    args = p.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]+", args.workspace):
        p.error("Invalid workspace")

    # Never send operator credentials through a proxy or redirect.
    class LocalOnly(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), LocalOnly())
    while True:
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{args.port}/state",
                headers={"Authorization": "Bearer " + args.key.read_text().strip()},
            )
            with client.open(req, timeout=5) as res:
                board = project(json.load(res), args.name, args.workspace, time.time())
            tmp = args.output.with_suffix(".tmp")
            tmp.write_text(json.dumps(board))
            tmp.chmod(0o640)
            tmp.replace(args.output)
        except (OSError, ValueError, TypeError, KeyError) as error:
            print("Snapshot unavailable", type(error).__name__, flush=True)
        time.sleep(3)


if __name__ == "__main__":
    main()
