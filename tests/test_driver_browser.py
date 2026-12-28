"""Exercise the static operator surface without a scheduler or live credentials."""

import os
import time
from pathlib import Path

import pytest


@pytest.mark.browser_e2e
@pytest.mark.skipif(
    os.environ.get("SYMPHONY_BROWSER_E2E") != "1", reason="opt-in Chromium"
)
def test_operator_journey():
    api = pytest.importorskip("playwright.sync_api")
    static = Path(__file__).parents[1] / "src/symphony/web/static"
    root = dict(
        identifier="T-1",
        title="Publish guide",
        priority=1,
        available=True,
        description="**Goal** for the release",
    )
    issues = [
        root,
        dict(root, identifier="T-2", parent="T-1"),
        dict(root, identifier="T-3", parent="T-1", blockers=["T-2"]),
        dict(root, identifier="T-4", parent="T-1", available=False),
    ]
    d = dict(
        phase="new", rev=1, messages=[], related=[], sources=[], workers=[], github={}
    )
    state = dict(epic=d, issues=issues)
    posts = []
    errors = []

    def stub(route):
        path = route.request.url.split("example.test")[1].split("?")[0]
        if path == "/":
            html = (
                (static / "index.html")
                .read_text()
                .replace(
                    '<html lang="en">',
                    '<html lang="en" data-linear-snapshot data-driver-controls>',
                )
            )
            return route.fulfill(body=html, content_type="text/html")
        if path.startswith("/static/"):
            return route.fulfill(path=static / Path(path).name)
        if path == "/api/v1/board":
            return route.fulfill(
                json=dict(
                    board=dict(
                        name="Test",
                        components={},
                        generated_at=time.time(),
                        synced_at=time.time(),
                        read_only=True,
                    ),
                    columns=[],
                    issues=[],
                    live={},
                )
            )
        if path == "/control/state":
            return route.fulfill(json=state)
        if path == "/control/driver":
            request = route.request
            assert request.headers["x-symphony-action"] == "1"
            body = request.post_data_json
            posts.append(body)
            assert body["rev"] == d["rev"]
            d["rev"] += 1
            op = body["op"]
            if op == "assign":
                d.update(
                    id="T-1-abcdef12",
                    ticket="T-1",
                    title=root["title"],
                    phase="design",
                    related=issues[1:3],
                    messages=[
                        dict(who="Driver", text="**Report**", at=1),
                        dict(who="Driver", text="Reply now", at=2),
                    ],
                )
            elif op == "approve":
                if len(posts) == 2:
                    return route.fulfill(
                        status=409, json={"error": "Review the new revision"}
                    )
                d.update(phase="build", running=True)
            elif op == "stop":
                d.update(
                    running=False,
                    blocked=True,
                    pr="https://github.com/example/repo/pull/1",
                    github=dict(ci="Failed"),
                )
            elif op == "reply":
                d["messages"].append(
                    dict(who="Generalist", text="Repair accepted", at=4)
                )
            elif op == "answer":
                d["messages"].append(dict(who="Driver", text="Answered", at=3))
            elif op == "retry":
                d.update(
                    phase="eval",
                    blocked=False,
                    published="a" * 40,
                    github=dict(ci="Pending"),
                )
            elif op == "deliver":
                d.update(phase="merge", running=True)
            return route.fulfill(json=state)
        return route.abort()

    with api.sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.set_default_timeout(3500)
        page.route("**/*", stub)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.on("dialog", lambda dialog: dialog.accept())
        page.goto("https://example.test/#/driver?ticket=T-1")

        def click(name):
            page.get_by_role("button", name=name, exact=True).click()

        page.get_by_text("Goal", exact=True).wait_for()
        assert page.locator(".driver-choice input:checked").count() == 2
        page.locator(".driver-choice input").first.uncheck()
        page.get_by_text("Waiting on T-2", exact=False).wait_for()
        click("Select full epic")
        click("Send to driver")
        page.get_by_text("Report", exact=True).wait_for()
        assert posts[-1]["children"] == ["T-2", "T-3"]
        click("Approve design & start work")
        page.get_by_text("Review the new revision").wait_for()
        click("Approve design & start work")
        click("Stop all workers")
        page.get_by_text("CI · Failed").wait_for()
        click("Ask only (read-only)")
        page.get_by_text("Write a message first.").wait_for()
        page.locator(".driver-page textarea").fill("Why?")
        click("Ask only (read-only)")
        page.get_by_text("Answered").wait_for()
        assert posts[-1]["text"] == "Why?"
        for width, font in [(1440, 100), (390, 100), (1440, 200)]:
            page.set_viewport_size(dict(width=width, height=844))
            page.evaluate(
                "size=>document.documentElement.style.fontSize=size", f"{font}%"
            )
            assert page.evaluate(
                "document.documentElement.scrollWidth<=innerWidth && [...document.querySelectorAll('.driver-page,.driver-grid')].every(n=>n.scrollWidth<=n.clientWidth)"
            )
        assert posts[-1]["op"] == "answer"
        page.locator(".driver-page textarea").fill("Fix the regression")
        click("Send instructions & rework")
        page.get_by_text("Repair accepted").wait_for()
        assert posts[-1]["op"] == "reply" and posts[-1]["text"] == "Fix the regression"
        click("Retry current step")
        click("Approve evaluation & merge after CI")
        page.get_by_text("Cancel pending merge").wait_for()
        assert posts[-1]["sha"] == "a" * 40
        assert not errors
        browser.close()
