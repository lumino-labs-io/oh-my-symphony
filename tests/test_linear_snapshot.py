from scripts.linear_snapshot import project


def test_worker_status_and_backlog_are_distinct():
    rows = [
        dict(
            identifier="T-1", title="Prior", priority=2, state={"name": "In Progress"}
        ),
        dict(
            identifier="T-2",
            title="Next",
            priority=1,
            parent={"identifier": "T-1"},
            state={"name": "Backlog"},
            blockers=["T-1"],
        ),
    ]
    state = dict(
        inventory=dict(timestamp=100, issues=rows),
        epic=dict(
            running=True,
            workers=[dict(id="T-2", role="Driver", message="Reviewing", started=95)],
            verified=["T-1"],
            secret="sensitive",
            messages=[{"text": "sensitive"}],
        ),
    )
    board = project(state, "Example", "example", 101)
    assert board["board"]["read_only"]
    assert "sensitive" not in str(board)
    assert list(board["live"]) == ["T-2"]
    first = board["issues"][0]
    assert (
        first["identifier"] == "T-2"
        and first["priority"] == 0
        and first["request"] == "T-1"
    )
    assert first["state"] == "Backlog" and first["blocked_by"] == ["T-1"]
    state["epic"].update(running=False, blocked=True, ticket="T-1")
    board = project(state, "Example", "example", 102)
    assert not board["live"] and board["issues"][1]["attention"]


def test_parallel_workers_and_missing_inventory_row():
    state = dict(
        inventory=dict(timestamp=100, issues=[]),
        epic=dict(
            running=True,
            workers=[
                dict(id="T-1", role="Generalist", title="One"),
                dict(id="T-2", role="Driver", title="Two"),
            ],
        ),
    )
    b = project(state, "Example", "example", 101)
    assert len(b["issues"]) == len(b["live"]) == 2
    assert all(i["state"] == "Unlisted" for i in b["issues"])
