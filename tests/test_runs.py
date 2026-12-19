"""Runs: listing, looking one up, waiting for one, stopping one."""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

import httpx2
import pytest

from lodol import (
    APIConnectionError,
    APIResponseValidationError,
    BadRequestError,
    ConflictError,
    Deleted,
    Lodol,
    NotFoundError,
    PermissionDeniedError,
    RetryOptions,
    Run,
    RunFailedError,
    RunStatus,
    Step,
    StepStatus,
    WaitTimeoutError,
    Workflow,
)
from tests.conftest import FakeAPI, FakeClock, approval_json, respond, run_json


def runs_page(*ids: str, next_cursor: str | None = None) -> dict[str, object]:
    return {
        "runs": [run_json(id=i, status="success") for i in ids],
        "next_cursor": next_cursor,
    }


# ── Listing ──────────────────────────────────────────────────────────────


def test_list_fetches_only_as_far_as_you_go(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(200, runs_page(*[f"r{i}" for i in range(100)])))

    runs = client.runs.list()
    assert api.requests == []  # nothing yet: nothing has been looped over

    first = next(iter(runs))

    assert first.id == "r0"
    assert api.sent() == ("GET", "/runs", {"limit": "100"})


def test_list_pages_through_everything(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(200, runs_page(*[f"r{i}" for i in range(100)], next_cursor="c1")),
        respond(200, runs_page("r100", "r101")),
    )

    ids = [run.id for run in client.runs.list()]

    assert ids == [f"r{i}" for i in range(102)]
    # The next page is the one the cursor names.
    assert api.sent(1)[2] == {"limit": "100", "cursor": "c1"}
    assert len(api.requests) == 2


def test_list_stops_where_the_api_gives_no_cursor(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(200, runs_page(*[f"r{i}" for i in range(100)])))

    assert len(list(client.runs.list())) == 100
    assert len(api.requests) == 1


def test_list_with_a_limit_asks_for_no_more(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(200, runs_page("r1", "r2", "r3")))

    runs = list(client.runs.list(limit=3))

    assert [run.id for run in runs] == ["r1", "r2", "r3"]
    assert api.sent() == ("GET", "/runs", {"limit": "3"})
    assert len(api.requests) == 1


def test_a_limit_over_a_page_spans_pages(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(200, runs_page(*[f"r{i}" for i in range(100)], next_cursor="c1")),
        respond(200, runs_page(*[f"r{i}" for i in range(100, 150)], next_cursor="c2")),
    )

    runs = list(client.runs.list(limit=150))

    assert len(runs) == 150
    assert api.sent(1)[2] == {"limit": "50", "cursor": "c1"}


def test_list_one_workflows_runs(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(200, runs_page("r1")))

    list(client.runs.list(workflow=Workflow(id="665f", name="Monthly report"), limit=5))

    assert api.sent()[2] == {"limit": "5", "workflow_id": "665f"}


def test_list_failed_runs_since_a_date(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(200, runs_page("r1")))

    list(client.runs.list(status="failed", started_from=dt.date(2026, 10, 1)))

    assert api.sent()[2] == {"limit": "100", "status": "failed", "from": "2026-10-01"}


def test_list_by_several_statuses_on_every_page(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(200, runs_page(*[f"r{i}" for i in range(100)], next_cursor="c1")),
        respond(200, runs_page("r100")),
    )

    runs = client.runs.list(
        status=["failed", RunStatus.STOPPED, "failed"], search=" Acme "
    )

    assert len(list(runs)) == 101
    for request in api.requests:
        # Repeated, once each, as the API takes several.
        assert request.url.params.get_list("status") == ["failed", "stopped"]
        assert request.url.params["search"] == "Acme"
    assert api.requests[1].url.params["cursor"] == "c1"


def test_a_status_given_as_a_runstatus(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(200, runs_page("r1")))

    list(client.runs.list(status=RunStatus.AWAITING_APPROVAL))

    assert api.sent()[2]["status"] == "awaiting_approval"


@pytest.mark.parametrize(
    ("started_from", "started_to", "sent"),
    [
        # A time without a timezone goes as it is; Lodol reads it as UTC.
        (
            dt.datetime(2026, 10, 1, 9, 30),
            None,
            {"from": "2026-10-01T09:30:00"},
        ),
        (
            None,
            dt.datetime(2026, 10, 1, 9, 30, tzinfo=dt.timezone(dt.timedelta(hours=2))),
            {"to": "2026-10-01T09:30:00+02:00"},
        ),
        (
            dt.date(2026, 10, 1),
            dt.datetime(2026, 10, 1, 0, 0, 1),
            {"from": "2026-10-01", "to": "2026-10-01T00:00:01"},
        ),
    ],
)
def test_list_by_when_runs_started(
    client: Lodol,
    api: FakeAPI,
    started_from: dt.date | None,
    started_to: dt.date | None,
    sent: dict[str, str],
) -> None:
    api.queue(respond(200, runs_page("r1")))

    list(client.runs.list(started_from=started_from, started_to=started_to))

    assert api.sent()[2] == {"limit": "100", **sent}


@pytest.mark.parametrize(
    ("started_from", "started_to"),
    [
        (dt.date(2026, 10, 2), dt.date(2026, 10, 1)),
        (dt.date(2026, 10, 1), dt.date(2026, 10, 1)),
        # A date is the start of its day.
        (dt.date(2026, 10, 1), dt.datetime(2026, 10, 1)),
        # 10:00 at UTC+2 is 08:00 UTC, before 09:00 UTC.
        (
            dt.datetime(2026, 10, 1, 9, 0),
            dt.datetime(2026, 10, 1, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=2))),
        ),
    ],
)
def test_a_range_that_ends_before_it_starts_is_refused(
    client: Lodol, api: FakeAPI, started_from: dt.date, started_to: dt.date
) -> None:
    with pytest.raises(ValueError, match="started_to .* must be after started_from"):
        client.runs.list(started_from=started_from, started_to=started_to)

    assert api.requests == []


def test_a_status_runs_arent_listed_by_is_refused(client: Lodol, api: FakeAPI) -> None:
    """Lodol ignores a status it doesn't know, and with none left lists every
    run: a typo in a loop that deletes would delete them all."""
    with pytest.raises(ValueError) as exc:
        client.runs.list(status=["failed", "faild"])

    assert str(exc.value) == (
        "'faild' isn't a status runs can be listed by. Use one of 'queued', "
        "'running', 'waiting', 'awaiting_approval', 'paused', 'success', "
        "'failed', 'stopped'."
    )
    assert api.requests == []


def test_stopping_isnt_a_status_runs_are_listed_by(client: Lodol) -> None:
    with pytest.raises(ValueError, match="listed as 'running' until it has stopped"):
        client.runs.list(status=RunStatus.STOPPING)


@pytest.mark.parametrize(
    ("filters", "error", "complaint"),
    [
        ({"status": []}, ValueError, "status is an empty list"),
        ({"status": 3}, TypeError, "a status, or a list of them, not int"),
        ({"status": [RunStatus.FAILED, 3]}, TypeError, "text or a RunStatus, not int"),
        ({"status": b"failed"}, TypeError, "text or a RunStatus, not int"),
        ({"started_from": "2026-10-01"}, TypeError, "a datetime or a date, not str"),
        ({"started_to": 1759276800}, TypeError, "a datetime or a date, not int"),
        ({"search": "  "}, ValueError, "search is empty"),
        ({"search": 4471}, TypeError, "search must be text, not int"),
        ({"workflow": 665}, TypeError, "workflow id or a Workflow"),
    ],
)
def test_filters_are_checked_before_anything_is_sent(
    client: Lodol,
    api: FakeAPI,
    filters: dict[str, Any],
    error: type[Exception],
    complaint: str,
) -> None:
    with pytest.raises(error, match=complaint):
        client.runs.list(**filters)

    assert api.requests == []


def test_each_loop_starts_from_the_newest(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(200, runs_page("r1")), respond(200, runs_page("r1")))
    runs = client.runs.list(limit=1)

    assert [run.id for run in runs] == [run.id for run in runs] == ["r1"]


def test_list_parses_runs(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            200,
            {
                "runs": [
                    run_json(
                        version_id="6683",
                        workflow_name="Monthly report",
                        status="success",
                        started_at="2026-01-15T10:30:00+00:00",
                        completed_at="2026-01-15T10:30:03+00:00",
                    )
                ]
            },
        )
    )

    (run,) = client.runs.list(limit=1)

    assert run.workflow_name == "Monthly report"
    assert run.version_id == "6683"
    assert run.completed_at is not None and run.started_at is not None
    assert (run.completed_at - run.started_at).total_seconds() == 3
    assert run.steps is None


@pytest.mark.parametrize("limit", [0, -1, 2.5, True])
def test_list_refuses_a_bad_limit(client: Lodol, limit: object) -> None:
    with pytest.raises(ValueError, match="limit must be"):
        client.runs.list(limit=limit)  # type: ignore[arg-type]


def test_list_says_what_it_is(client: Lodol) -> None:
    assert repr(client.runs.list(limit=5)) == (
        "<Paginator: up to 5 runs, newest first; loop over it to fetch them>"
    )


# ── Looking one up ───────────────────────────────────────────────────────


def test_get(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(200, run_json(status="running", error=None)))

    run = client.runs.get("683b")

    assert api.sent() == ("GET", "/runs/683b", {})
    assert run.status == RunStatus.RUNNING
    assert run.steps is None


def test_get_with_steps(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            200,
            run_json(
                status="failed",
                error="Step 2 failed",
                steps=[
                    {"index": 0, "status": "completed", "result": {"rows": 3}},
                    {
                        "index": 1,
                        "status": "failed",
                        "result": None,
                        "error": "Bad address",
                    },
                ],
            ),
        )
    )

    run = client.runs.get(Run(id="683b", status="running"), include_steps=True)

    assert api.sent()[2] == {"include_step_results": "true"}
    assert run.steps == [
        Step(index=0, status="completed", result={"rows": 3}),
        Step(index=1, status="failed", error="Bad address"),
    ]
    assert run.finished and not run.succeeded


def test_get_unknown(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(404, {"error": "Execution not found"}))

    with pytest.raises(NotFoundError):
        client.runs.get("683b")


# ── Waiting ──────────────────────────────────────────────────────────────


def test_wait_checks_often_at_first_then_less_often(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    api.queue(
        *[respond(200, run_json(status="running"))] * 9,
        respond(200, run_json(status="success")),
        respond(200, run_json(status="success", steps=[])),
    )

    run = client.runs.wait("683b")

    assert run.succeeded and run.steps == []
    # A long run costs few of the workspace's requests a minute.
    assert clock.sleeps == pytest.approx(
        [1.0, 1.5, 2.25, 3.375, 5.0625, 7.59375, 10.0, 10.0, 10.0]
    )


def test_wait_without_steps(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(200, run_json(status="success")))

    run = client.runs.wait("683b", include_steps=False)

    assert run.succeeded
    assert len(api.requests) == 1


def test_a_failed_run_raises_with_the_run(client: Lodol, api: FakeAPI) -> None:
    failed = run_json(
        status="failed",
        error="The recipient address is invalid.",
        steps=[
            {
                "index": 0,
                "status": "failed",
                "error": "The recipient address is invalid.",
            }
        ],
    )
    api.queue(respond(200, run_json(status="failed")), respond(200, failed))

    with pytest.raises(RunFailedError) as exc:
        client.runs.wait("683b")

    assert str(exc.value) == "Run 683b failed: The recipient address is invalid."
    assert exc.value.run.status == "failed"
    assert exc.value.run.steps is not None and exc.value.run.steps[0].status == "failed"


def test_a_failure_without_a_run_error_names_the_failed_steps(
    client: Lodol, api: FakeAPI
) -> None:
    failed = run_json(
        status="failed",
        steps=[
            {"index": 0, "status": "completed"},
            {"index": 1, "status": "failed", "error": "Sheet not found"},
        ],
    )
    api.queue(respond(200, run_json(status="failed")), respond(200, failed))

    with pytest.raises(RunFailedError, match="Run 683b failed: Sheet not found"):
        client.runs.wait("683b")


def test_a_step_that_carried_on_isnt_named_as_the_failure(
    client: Lodol, api: FakeAPI
) -> None:
    failed = run_json(
        status="failed",
        steps=[
            {"index": 0, "status": "continued", "error": "Slack didn't answer"},
            {"index": 1, "status": "skipped", "reason": "This step is turned off."},
            {"index": 2, "status": "failed", "error": "Sheet not found"},
        ],
    )
    api.queue(respond(200, run_json(status="failed")), respond(200, failed))

    with pytest.raises(RunFailedError) as exc:
        client.runs.wait("683b")

    assert str(exc.value) == "Run 683b failed: Sheet not found"


def test_a_step_that_carried_on_doesnt_fail_the_run(
    client: Lodol, api: FakeAPI
) -> None:
    steps = [
        {"index": 0, "status": "continued", "error": "Slack didn't answer"},
        {"index": 1, "status": "completed", "result": "Sent", "attempts": 3},
    ]
    api.queue(
        respond(200, run_json(status="success")),
        respond(200, run_json(status="success", steps=steps)),
    )

    run = client.runs.wait("683b")

    assert run.succeeded
    assert run.steps is not None
    assert [step.status for step in run.steps] == [
        StepStatus.CONTINUED,
        StepStatus.COMPLETED,
    ]
    assert run.steps[1].attempts == 3


def test_a_failure_with_no_reason_at_all(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(200, run_json(status="failed")))

    with pytest.raises(RunFailedError, match="Lodol gave no reason"):
        client.runs.wait("683b", include_steps=False)


def test_a_stopped_run_raises(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(200, run_json(status="stopped")),
        respond(200, run_json(status="stopped")),
    )

    with pytest.raises(RunFailedError, match="Run 683b was stopped before it finished"):
        client.runs.wait("683b")


def test_wait_gives_up_at_its_timeout_and_says_why(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    api.queue(
        respond(200, run_json(status="running")),
        respond(200, run_json(status="awaiting_approval")),
        respond(200, run_json(status="awaiting_approval")),
    )

    with pytest.raises(WaitTimeoutError) as exc:
        client.runs.wait("683b", timeout=2)

    assert isinstance(exc.value, TimeoutError)
    assert exc.value.run is not None
    assert exc.value.run.status == "awaiting_approval"
    assert str(exc.value) == (
        "Stopped waiting for run 683b after 2 seconds: it is waiting for someone "
        "to answer an approval request. The run carries on; wait for it again, or "
        "stop it with runs.stop()."
    )
    # It never sleeps past the deadline.
    assert sum(clock.sleeps) == pytest.approx(2.0)


def test_a_zero_timeout_looks_once(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    api.queue(respond(200, run_json(status="queued")))

    with pytest.raises(WaitTimeoutError, match="it is still waiting to start"):
        client.runs.wait("683b", timeout=0)

    assert len(api.requests) == 1
    assert clock.sleeps == []


def test_a_zero_timeout_looks_once_at_a_run_just_started(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    # A run in hand that hasn't finished is checked after a pause, but a
    # deadline already come still gets its one look, and may find it done.
    api.queue(
        respond(202, run_json(status="queued")),
        respond(200, run_json(status="success")),
        respond(200, run_json(status="success", steps=[])),
    )

    run = client.workflows.run("665f", wait=True, timeout=0)

    assert run.succeeded
    assert len(api.requests) == 3
    assert sum(clock.sleeps) == 0


def test_a_zero_timeout_on_a_run_in_hand_says_what_it_saw(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    api.queue(respond(200, run_json(status="running")))

    with pytest.raises(WaitTimeoutError, match="it is still running"):
        client.runs.wait(Run.from_api(run_json(status="queued")), timeout=0)

    assert len(api.requests) == 1


@pytest.mark.parametrize("timeout", [-1, "60"])
def test_wait_refuses_a_bad_timeout(client: Lodol, timeout: object) -> None:
    with pytest.raises((ValueError, TypeError), match="timeout"):
        client.runs.wait("683b", timeout=timeout)  # type: ignore[arg-type]


def test_wait_rides_out_outages_and_rate_limits(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    """Each look gets its own retries; when those run out too, the wait just
    looks again later, and once the API asks for longer, it waits longer."""
    down = respond(503, {"error": "Down for a moment"})
    limited = respond(429, {"error": "Rate limit exceeded."}, {"Retry-After": "30"})
    api.queue(
        respond(200, run_json(status="running")),
        down,
        down,
        down,
        httpx2.ConnectError("refused"),
        httpx2.ConnectError("refused"),
        httpx2.ConnectError("refused"),
        limited,
        limited,
        limited,
        respond(200, run_json(status="success")),
        respond(200, run_json(status="success", steps=[])),
    )

    run = client.runs.wait("683b")

    assert run.succeeded
    assert 30.0 in clock.sleeps


def test_wait_gives_up_when_it_cant_look_for_too_long(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    api.queue(*[httpx2.ConnectError("refused")] * 300)

    with pytest.raises(APIConnectionError):
        client.runs.wait("683b")

    # About five minutes of trying, not forever.
    assert 300 <= sum(clock.sleeps) <= 330


def test_wait_doesnt_ride_out_a_real_answer(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(404, {"error": "Execution not found"}))

    with pytest.raises(NotFoundError):
        client.runs.wait("683b")


def test_wait_says_what_the_run_is_doing(
    client: Lodol, api: FakeAPI, caplog: pytest.LogCaptureFixture
) -> None:
    api.queue(
        respond(200, run_json(status="queued")),
        respond(200, run_json(status="awaiting_approval")),
        respond(200, run_json(status="success")),
        respond(200, run_json(status="success", steps=[])),
    )

    with caplog.at_level(logging.INFO, logger="lodol"):
        client.runs.wait(Run(id="683b", status="queued"))

    lines = [r.getMessage() for r in caplog.records if r.name == "lodol"]
    # Said once per change, not on every look.
    assert lines == ["Run 683b is waiting for someone to answer an approval request"]


# ── Stopping ─────────────────────────────────────────────────────────────


def test_stop_returns_the_whole_run(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            200,
            run_json(
                status="stopping",
                version_id="6683",
                workflow_name="Monthly report",
                is_trigger_listener=False,
                created_at="2026-10-13T09:00:00+00:00",
                started_at="2026-10-13T09:00:01+00:00",
                completed_at=None,
                error=None,
                outputs={},
                retry_of="682a",
                retry_options={"from_start": False, "from_failed_step": False},
            ),
        )
    )

    run = client.runs.stop("683b")

    assert api.sent() == ("POST", "/runs/683b/stop", {})
    assert api.last.headers["Idempotency-Key"].startswith("lodol-run-stop-")
    assert run.status == RunStatus.STOPPING and not run.finished
    assert (run.workflow_id, run.version_id) == ("665f", "6683")
    assert run.workflow_name == "Monthly report"
    assert run.started_at is not None and run.completed_at is None
    assert run.retry_of == "682a" and run.retry_options == RetryOptions()


def test_stop_on_an_older_lodol(client: Lodol, api: FakeAPI) -> None:
    """Which answered with only the run's id and status."""
    api.queue(respond(200, {"id": "683b", "status": "stopping"}))

    run = client.runs.stop("683b")

    assert run == Run(id="683b", status="stopping")


def test_stopping_a_run_that_already_finished_returns_it(
    client: Lodol, api: FakeAPI
) -> None:
    """A run that finishes just as it is stopped (a wait timed out, say) is
    no error: it is returned as it finished."""
    api.queue(
        respond(
            400,
            {
                "error": "Execution already success",
                "error_code": "run_already_finished",
            },
        ),
        respond(200, run_json(status="success")),
    )

    run = client.runs.stop("683b")

    assert run.succeeded
    assert api.sent(1)[0:2] == ("GET", "/runs/683b")


def test_stop_raises_other_refusals(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(400, {"error": "Something else"}))

    with pytest.raises(BadRequestError, match="Something else"):
        client.runs.stop("683b")


def test_stop_goes_by_the_code_not_the_wording(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(400, {"error": "Execution already success"}))

    with pytest.raises(BadRequestError):
        client.runs.stop("683b")


# ── Deleting ─────────────────────────────────────────────────────────────


def test_delete(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            200,
            {"id": "683b", "deleted": True, "restorable_until": None},
        )
    )

    deleted = client.runs.delete(Run.from_api(run_json(status="success")))

    assert deleted == Deleted(id="683b")
    assert api.sent() == ("DELETE", "/runs/683b", {})
    # Keyed, so a retry can't delete twice.
    assert api.last.headers["Idempotency-Key"].startswith("lodol-run-delete-")
    assert api.body() is None


def test_deleting_a_run_still_going_raises(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            409,
            {
                "error": "Stop this run before deleting it.",
                "error_code": "run_not_finished",
            },
        )
    )

    with pytest.raises(ConflictError) as exc:
        client.runs.delete("683b")

    assert exc.value.code == "run_not_finished"
    assert str(exc.value).startswith("Stop this run before deleting it.")
    # A refusal isn't retried: nothing about the run changes by asking again.
    assert len(api.requests) == 1


@pytest.mark.parametrize(
    ("status", "message", "error_type"),
    [
        (
            403,
            "The member this API key acts for is not allowed to delete runs "
            "in this workspace",
            PermissionDeniedError,
        ),
        (404, "Execution not found", NotFoundError),
    ],
)
def test_delete_refusals_carry_the_servers_words(
    client: Lodol, api: FakeAPI, status: int, message: str, error_type: type[Exception]
) -> None:
    api.queue(respond(status, {"error": message}))

    with pytest.raises(error_type) as exc:
        client.runs.delete("683b")

    assert str(exc.value) == message


# ── Retrying ─────────────────────────────────────────────────────────────


def retry_json(**fields: object) -> dict[str, object]:
    return {
        "id": "684c",
        "retry_of": "683b",
        "workflow_id": "665f",
        "version_id": "6683",
        "workflow_name": "Monthly report",
        "from": "failed_step",
        "version": "latest",
        "failed_step": {"error_type": "step_failed", "retryable": True},
        "status": "queued",
        **fields,
    }


def test_retry_picks_up_at_the_failed_step(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(202, retry_json()))

    retry = client.runs.retry("683b")

    assert api.sent() == ("POST", "/runs/683b/retry", {})
    assert api.body() == {"from": "failed_step"}
    assert api.last.headers["Idempotency-Key"].startswith("lodol-run-retry-")
    assert retry.id == "684c" and retry.retry_of == "683b"
    assert retry.status == "queued"
    assert (retry.workflow_id, retry.version_id) == ("665f", "6683")
    assert retry.workflow_name == "Monthly report"
    # What the SDK doesn't model is still there.
    assert retry.raw["version"] == "latest"
    # The start of a run doesn't say how it could be retried.
    assert retry.retry_options is None


def test_retry_from_the_start(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(202, retry_json(**{"from": "start"})))

    client.runs.retry(Run(id="683b", status="failed"), from_start=True)

    assert api.body() == {"from": "start"}


def test_every_retry_gets_its_own_key(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(202, retry_json()), respond(202, retry_json()))

    client.runs.retry("683b")
    client.runs.retry("683b")

    first, second = (request.headers["Idempotency-Key"] for request in api.requests)
    assert first != second


def test_retry_with_your_own_key(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(202, retry_json()))

    client.runs.retry("683b", idempotency_key="retry:683b")

    assert api.last.headers["Idempotency-Key"] == "retry:683b"


def test_a_retry_is_sent_again_with_the_same_key(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    api.queue(httpx2.ReadTimeout("slow"), respond(202, retry_json()))

    assert client.runs.retry("683b").id == "684c"

    first, second = api.requests
    assert first.headers["Idempotency-Key"] == second.headers["Idempotency-Key"]


def test_retry_and_wait(client: Lodol, api: FakeAPI, clock: FakeClock) -> None:
    api.queue(
        respond(202, retry_json()),
        respond(200, run_json(id="684c", status="running")),
        respond(200, run_json(id="684c", status="success")),
        respond(200, run_json(id="684c", status="success", steps=[])),
    )

    retry = client.runs.retry("683b", wait=True, timeout=600)

    assert retry.succeeded and retry.steps == []
    assert [api.sent(i)[1] for i in range(4)] == [
        "/runs/683b/retry",
        "/runs/684c",
        "/runs/684c",
        "/runs/684c",
    ]
    # A retry just queued isn't checked at once.
    assert clock.sleeps == [1.0, 1.5]


def test_a_retry_that_fails_again_raises(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    failed = run_json(id="684c", status="failed", error="Sheet not found")
    api.queue(respond(202, retry_json()), respond(200, failed), respond(200, failed))

    with pytest.raises(RunFailedError, match="Run 684c failed: Sheet not found"):
        client.runs.retry("683b", wait=True)


def test_a_run_that_cant_be_retried_that_way_is_a_conflict(
    client: Lodol, api: FakeAPI
) -> None:
    message = (
        "This run failed before Lodol kept where runs fail, so it can only be "
        "retried from the start."
    )
    api.queue(respond(409, {"error": message, "error_code": "run_not_retryable"}))

    with pytest.raises(ConflictError) as exc:
        client.runs.retry("683b")

    assert exc.value.code == "run_not_retryable"
    assert str(exc.value) == message
    assert len(api.requests) == 1


def test_a_retry_timeout_needs_wait(client: Lodol, api: FakeAPI) -> None:
    with pytest.raises(ValueError, match="needs wait=True"):
        client.runs.retry("683b", timeout=60)

    assert api.requests == []


@pytest.mark.parametrize(
    ("options", "complaint"),
    [
        ({"wait": True, "timeout": -1}, "timeout must be 0 or more"),
        ({"wait": True, "timeout": float("nan")}, "not nan"),
        ({"idempotency_key": " "}, "idempotency_key is empty"),
    ],
)
def test_a_retry_is_checked_before_anything_is_sent(
    client: Lodol, api: FakeAPI, options: dict[str, Any], complaint: str
) -> None:
    with pytest.raises(ValueError, match=complaint):
        client.runs.retry("683b", **options)

    assert api.requests == []


def test_a_workflow_is_not_a_run_to_retry(client: Lodol) -> None:
    with pytest.raises(TypeError, match="Expected a run id or a Run, not Workflow"):
        client.runs.retry(Workflow(id="665f", name="x"))  # type: ignore[arg-type]


def test_a_run_says_how_it_can_be_retried(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            200,
            run_json(
                status="failed",
                retry_of="682a",
                retry_options={"from_start": True, "from_failed_step": False},
            ),
        )
    )

    run = client.runs.get("683b")

    assert run.retry_of == "682a"
    assert run.retry_options == RetryOptions(from_start=True, from_failed_step=False)


# ── Waiting on a listener ────────────────────────────────────────────────


def test_waiting_on_a_listening_workflow_returns_it(
    client: Lodol, api: FakeAPI
) -> None:
    """Its status reads "running" for as long as it listens, so a wait would
    never end."""
    api.queue(
        respond(
            200,
            run_json(
                status="running", is_trigger_listener=True, workflow_name="New invoices"
            ),
        )
    )

    with pytest.warns(
        UserWarning, match="'New invoices' starts from its own"
    ) as warned:
        run = client.runs.wait("683b")

    assert run.is_trigger_listener and run.status == "running"
    assert len(api.requests) == 1
    # Pointed at the caller's own line.
    assert warned[0].filename == __file__


def test_waiting_on_a_listener_already_in_hand_checks_it_at_once(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    listener = Run.from_api(run_json(status="running", is_trigger_listener=True))
    api.queue(respond(200, run_json(status="running", is_trigger_listener=True)))

    with pytest.warns(UserWarning):
        client.runs.wait(listener)

    assert clock.sleeps == []


def test_a_stopped_listener_is_waited_for_as_a_stopped_run(
    client: Lodol, api: FakeAPI
) -> None:
    api.queue(
        respond(200, run_json(status="stopped", is_trigger_listener=True)),
        respond(200, run_json(status="stopped", is_trigger_listener=True, steps=[])),
    )

    with pytest.raises(RunFailedError, match="stopped"):
        client.runs.wait("683b")


def test_a_wait_that_could_never_look_says_so(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    api.queue(*[httpx2.ConnectError("refused")] * 30)

    with pytest.raises(WaitTimeoutError) as exc:
        client.runs.wait("683b", timeout=5)

    assert exc.value.run is None
    assert "after 5 seconds: it couldn't be checked" in str(exc.value)


def test_a_timeout_doesnt_pass_off_an_old_status_as_current(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    api.queue(*[httpx2.ConnectError("refused")] * 30)
    known = Run(id="683b", status="queued")

    with pytest.raises(WaitTimeoutError) as exc:
        client.runs.wait(known, timeout=5)

    assert "it couldn't be checked" in str(exc.value)
    assert exc.value.run is known


# ── Waiting, under pressure ──────────────────────────────────────────────


def test_a_run_that_succeeded_is_never_reported_as_an_error(
    client: Lodol, api: FakeAPI, clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """Once the run has finished, failing to fetch its step results doesn't
    turn its outcome into an exception: it comes back without them."""
    api.queue(
        respond(200, run_json(status="success")),
        *[httpx2.ConnectError("refused")] * 100,
    )

    with caplog.at_level(logging.WARNING, logger="lodol"):
        run = client.runs.wait("683b")

    assert run.succeeded and run.steps is None
    assert "its step results couldn't be fetched" in caplog.text


def test_fetching_the_steps_rides_out_a_rate_limit(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    api.queue(
        respond(200, run_json(status="success")),
        respond(429, {"error": "Rate limit exceeded."}, {"Retry-After": "20"}),
        respond(
            200, run_json(status="success", steps=[{"index": 0, "status": "completed"}])
        ),
    )

    run = client.runs.wait("683b")

    assert run.steps is not None
    assert 20.0 in clock.sleeps


def test_a_failed_run_raises_even_without_its_steps(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    api.queue(
        respond(200, run_json(status="failed", error="Sheet not found")),
        *[httpx2.ConnectError("refused")] * 100,
    )

    with pytest.raises(RunFailedError, match="Sheet not found") as exc:
        client.runs.wait("683b")

    assert exc.value.run.steps is None


def test_wait_keeps_its_deadline_through_rate_limits(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    """Each check gets no retries of its own and the wait paces them, so a
    long Retry-After can't carry a wait past its deadline (0.1 slept 121s
    of a 5s wait)."""
    limited = respond(429, {"error": "Rate limit exceeded."}, {"Retry-After": "60"})
    api.queue(respond(200, run_json(status="running")), *[limited] * 5)

    with pytest.raises(WaitTimeoutError, match="after 5 seconds: it is still running"):
        client.runs.wait("683b", timeout=5)

    assert sum(clock.sleeps) <= 5
    assert len(api.requests) <= 3


def test_a_check_gets_no_longer_than_the_deadline_leaves(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    api.queue(*[respond(200, run_json(status="running"))] * 3)

    with pytest.raises(WaitTimeoutError):
        client.runs.wait("683b", timeout=2.5)

    read_timeouts = [request.extensions["timeout"]["read"] for request in api.requests]
    assert read_timeouts[0] == 2.5
    # Never less than a second, however close the deadline.
    assert all(1.0 <= timeout <= 2.5 for timeout in read_timeouts)


@pytest.mark.parametrize("status", [429, 503])
def test_wait_never_sleeps_through_a_long_retry_after(
    client: Lodol, api: FakeAPI, clock: FakeClock, status: int
) -> None:
    api.queue(
        respond(status, {"error": "Down for maintenance"}, {"Retry-After": "86400"}),
        respond(200, run_json(status="success")),
    )

    client.runs.wait("683b", include_steps=False)

    assert max(clock.sleeps) == 60.0


def allowance(limit: int, remaining: int, reset: float) -> dict[str, str]:
    return {
        "X-RateLimit-Limit": str(limit),
        "X-RateLimit-Remaining": str(remaining),
        "X-RateLimit-Reset": str(reset),
    }


def test_wait_paces_itself_to_the_workspaces_allowance(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    """On the Free plan's 5 requests a minute, one wait alone never checks
    more often than every 12 seconds."""
    running = respond(200, run_json(status="running"), allowance(5, 4, 50))
    api.queue(*[running] * 4, respond(200, run_json(status="success")))

    client.runs.wait("683b", include_steps=False)

    assert clock.sleeps == [12.0, 12.0, 12.0, 12.0]


def test_wait_holds_off_while_the_allowance_is_used_up(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    api.queue(
        respond(200, run_json(status="running"), allowance(200, 0, 37)),
        respond(200, run_json(status="success"), allowance(200, 199, 60)),
        respond(200, run_json(status="success", steps=[]), allowance(200, 198, 59)),
    )

    run = client.runs.wait("683b")

    assert run.steps == []
    assert clock.sleeps == [37.0]


def test_an_allowance_used_up_long_ago_doesnt_hold_off_a_wait(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    """The reset is counted from the response that gave it: five minutes
    later the window has long since started again."""
    api.queue(
        respond(200, run_json(status="running"), allowance(5, 0, 50)),
        respond(200, run_json(status="success"), allowance(5, 4, 60)),
    )
    run = client.runs.get("683b")
    clock.now += 300

    client.runs.wait(run, include_steps=False)

    assert clock.sleeps == [12.0]


def test_a_run_just_started_isnt_checked_at_once(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    def check(request: httpx2.Request) -> httpx2.Response:
        assert clock.sleeps, "checked before any wait"
        return respond(200, run_json(status="success"))

    api.queue(check)

    client.runs.wait(Run(id="683b", status="queued"), include_steps=False)


def test_a_run_given_by_id_is_checked_at_once(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    api.queue(respond(200, run_json(status="success")))

    client.runs.wait("683b", include_steps=False)

    assert clock.sleeps == []


def test_wait_says_what_a_stopping_run_is_doing(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    api.queue(*[respond(200, run_json(status="stopping"))] * 3)

    with pytest.raises(WaitTimeoutError, match="it is stopping"):
        client.runs.wait("683b", timeout=2)


# ── Paging, defensively ──────────────────────────────────────────────────


def test_a_page_longer_than_asked_for_loses_nothing(
    client: Lodol, api: FakeAPI
) -> None:
    """The next page starts after the whole of this one, so every run on it
    is given, not only as many as were asked for."""
    api.queue(
        respond(200, runs_page(*[f"r{i}" for i in range(150)], next_cursor="c1")),
        respond(200, runs_page("r150")),
    )

    ids = [run.id for run in client.runs.list()]

    assert ids == [f"r{i}" for i in range(151)]
    assert api.sent(1)[2]["cursor"] == "c1"


def test_a_page_longer_than_asked_for_still_keeps_to_the_limit(
    client: Lodol, api: FakeAPI
) -> None:
    api.queue(
        respond(200, runs_page(*[f"r{i}" for i in range(3)], next_cursor="c1")),
        respond(200, runs_page(*[f"s{i}" for i in range(5)], next_cursor="c2")),
    )

    ids = [run.id for run in client.runs.list(limit=5)]

    assert ids == ["r0", "r1", "r2", "s0", "s1"]
    assert api.sent(1)[2]["limit"] == "2"
    assert len(api.requests) == 2


def test_a_page_that_repeats_is_refused(client: Lodol, api: FakeAPI) -> None:
    page = {"approvals": [approval_json(id="a1")], "next_cursor": "a1"}
    api.queue(respond(200, page), respond(200, page))

    with pytest.raises(APIResponseValidationError, match="page after 'a1' again"):
        list(client.approvals.list(limit=5))


def test_a_run_that_finishes_at_the_deadline_comes_back_without_steps(
    client: Lodol, api: FakeAPI, clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """The outcome is known; fetching the steps would mean waiting out the
    rate limit past the deadline, so the run comes back without them."""
    api.queue(
        respond(200, run_json(status="running")),
        respond(200, run_json(status="success"), allowance(200, 0, 30)),
    )

    with caplog.at_level(logging.WARNING, logger="lodol"):
        run = client.runs.wait("683b", timeout=5)

    assert run.succeeded and run.steps is None
    assert len(api.requests) == 2
    assert "no time left before the wait's deadline" in caplog.text


def test_a_wait_refuses_a_timeout_of_nan(client: Lodol, api: FakeAPI) -> None:
    """No deadline is ever past nan, so it would wait forever."""
    with pytest.raises(
        ValueError, match="timeout must be a number of seconds, not nan"
    ):
        client.runs.wait("683b", timeout=float("nan"))

    assert api.requests == []
