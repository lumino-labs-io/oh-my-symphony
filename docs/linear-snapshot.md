# Monitor an external Linear driver

Use the static Inbox and Board when another service owns ticket assignment and execution.
The normal Symphony server and file tracker do not change. This mode never starts a second scheduler.

1. Serve the contents of `src/symphony/web/static` under `/static/`. Serve its index at `/`
   with `data-linear-snapshot` on the html element. Optionally include `data-driver-url`
   with the HTTPS address of the driver.
2. Run `python3 scripts/linear_snapshot.py --port PORT --key KEYFILE --output PRIVATE_DIR/board.json --name NAME --workspace SLUG`
   as an unprivileged user. The port is the local driver's port. The workspace slug
   is the path segment following linear.app. The key file holds its bearer token.
3. Serve only the resulting JSON at `/api/v1/board` with caching disabled. Protect
   the entire site with TLS and operator authentication. Restrict methods to GET and HEAD.
   Keep temporary files, the key, raw driver state and code outside the web root.

The adapter reads the driver's loopback GET /state endpoint every three seconds.
It expects inventory.timestamp (Unix seconds), inventory.issues (open Linear issues),
epic.running, epic.workers and optionally standalone runs. See the synthetic test for
the input fields. Workers supply their issue identifier as id and optional role,
title, message, started and updated. Only use a driver whose progress messages and
issue descriptions are safe for all viewers. This feed is not a general redactor.
It does not retrieve Linear directly. The displayed sync time refers to the
upstream inventory. The browser refreshes every five seconds and discards snapshots
older than twenty seconds. Use the driver for approvals and Linear for edits.
