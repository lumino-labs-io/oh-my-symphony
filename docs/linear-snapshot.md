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

## Optional operator controls

Use a dedicated operator-only deployment for write access. Anyone authenticated
to that deployment can read conversations and review media, stop jobs and approve
merges. Keep the read-only deployment separate if viewers have different permissions.

1. Add `data-driver-controls` alongside `data-linear-snapshot` on the html element.
2. Run `python3 scripts/driver_bridge.py --port PORT --key KEYFILE --origin https://HOST:PORT --socket PRIVATE_DIR/driver.sock`.
   Use the driver port for the first argument and the exact browser origin for
   the second port. Restrict the socket directory to the service user and the
   proxy group with setgid and no group writes. Only the proxy needs socket access.
3. Behind TLS and operator authentication, proxy only `/control/` to that Unix
   socket, preserving the path and Origin. Strip incoming Authorization and Cookie.
   Keep the board and static files GET/HEAD only. Disable caching, cross-origin
   access and framing. Never expose the key or raw loopback service.
4. Visit `/#/driver` or open a ticket in Inbox and choose View in Driver.
   One active assignment can contain multiple parallel workers. Assigning uses
   the Linear brief and selected children. The driver validates dependencies,
   ownership, revision, approval stage and published commit. A blocked reply
   preserves progress. Request changes can reset implementation. Delivery
   approval authorizes a squash merge after checks and may trigger deployment.

The bridge reads the same loopback state as the snapshot publisher. POSTs require
a matching Origin, JSON and X-Symphony-Action. Driver actions carry the displayed
revision. The separate pause/resume and start/stop routes control launches and
Linear polling respectively. Review files are limited to history, desktop and
mobile screenshots and a WebM walkthrough. Browser alerts require an open
Driver page and notification permission. To revert to monitoring, remove the
proxy location and controls attribute and stop the bridge.

Run the synthetic workflow with
`SYMPHONY_BROWSER_E2E=1 python -m pytest tests/test_driver_browser.py`
after installing Playwright and Chromium. The test intercepts all HTTP traffic.
