"""Connections, and how an app connects."""

from __future__ import annotations

import datetime as dt
import pickle
from collections.abc import Callable

import httpx2
import pytest

from lodol import (
    App,
    BadRequestError,
    ConnectInBrowserError,
    Connection,
    ConnectionTest,
    Deleted,
    Lodol,
    NotFoundError,
    PermissionDeniedError,
    Person,
)
from tests.conftest import FakeAPI, FakeClock, respond


def connection_json(**fields: object) -> dict[str, object]:
    return {
        "id": "6a2b",
        "app_id": "stripe",
        "app_name": "Stripe",
        "name": "Live key",
        "status": "connected",
        "sharing": "workspace",
        "in_use": True,
        "connected_by": {"id": "u1", "name": "Ada"},
        "last_test": None,
        "expires_at": None,
        "created_at": "2026-10-01T09:00:00+00:00",
        "updated_at": "2026-10-01T09:00:00+00:00",
        **fields,
    }


def test_list(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(200, {"connections": [connection_json()], "next_cursor": "1"}),
        respond(200, {"connections": [], "next_cursor": None}),
        respond(200, {"connections": [], "next_cursor": None}),
    )

    (stripe,) = client.connections.list()
    nothing = list(client.connections.list(app=App(id="gmail")))

    assert api.sent(0) == ("GET", "/connections", {"limit": "100"})
    assert api.sent(1) == ("GET", "/connections", {"limit": "100", "cursor": "1"})
    assert api.sent(2) == ("GET", "/connections", {"app_id": "gmail", "limit": "100"})
    assert stripe == Connection(
        id="6a2b",
        app_id="stripe",
        app_name="Stripe",
        name="Live key",
        status="connected",
        sharing="workspace",
        in_use=True,
        connected_by=Person(id="u1", name="Ada"),
        created_at=dt.datetime(2026, 10, 1, 9, tzinfo=dt.timezone.utc),
        updated_at=dt.datetime(2026, 10, 1, 9, tzinfo=dt.timezone.utc),
    )
    assert nothing == []


def test_create(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(201, connection_json(sharing="personal")))

    created = client.connections.create(
        "stripe", {"secretKey": "sk_live_x"}, name="Live key", sharing="personal"
    )

    assert api.sent() == ("POST", "/connections", {})
    assert api.body() == {
        "app_id": "stripe",
        "credentials": {"secretKey": "sk_live_x"},
        "name": "Live key",
        "sharing": "personal",
    }
    assert api.last.headers["Idempotency-Key"].startswith("lodol-connection-create-")
    assert created.sharing == "personal"


def test_a_create_is_sent_again_with_the_same_key(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    api.queue(httpx2.ReadTimeout("slow"), respond(201, connection_json()))

    client.connections.create("stripe", {"secretKey": "sk_live_x"})

    first, second = api.requests
    assert first.headers["Idempotency-Key"] == second.headers["Idempotency-Key"]


def test_an_app_that_connects_by_signing_in_says_where(
    client: Lodol, api: FakeAPI
) -> None:
    url = "https://app.lodol.com/apps"
    api.queue(
        respond(
            400,
            {
                "error": f"Gmail connects by signing in. Connect it on the Apps page: {url}",
                "error_code": "connect_in_browser",
                "connect_url": url,
            },
        ),
        # From a Lodol that doesn't say where, apart from in the message.
        respond(400, {"error": "Sign in.", "error_code": "connect_in_browser"}),
    )

    with pytest.raises(ConnectInBrowserError) as said:
        client.connections.create("gmail", {})
    with pytest.raises(BadRequestError) as unsaid:
        client.connections.create("gmail", {})

    assert said.value.connect_url == url and said.value.status_code == 400
    assert isinstance(unsaid.value, ConnectInBrowserError)
    assert unsaid.value.connect_url is None
    assert pickle.loads(pickle.dumps(said.value)).connect_url == url


@pytest.mark.parametrize("code", ["credentials_rejected", "connect_in_browser"])
def test_refusals_say_why_in_their_code(client: Lodol, api: FakeAPI, code: str) -> None:
    api.queue(respond(400, {"error": "Nothing was saved.", "error_code": code}))

    with pytest.raises(BadRequestError) as refused:
        client.connections.create("stripe", {"secretKey": "nope"})

    assert refused.value.code == code
    assert len(api.requests) == 1


@pytest.mark.parametrize(
    ("call", "error", "complaint"),
    [
        (
            lambda c: c.connections.create("stripe", [("secretKey", "x")]),
            TypeError,
            "credentials must be a dict",
        ),
        (
            lambda c: c.connections.create("stripe", {1: "x"}),
            TypeError,
            "Credential ids must be text",
        ),
        (
            lambda c: c.connections.create("stripe", {}, sharing="roles"),
            ValueError,
            "sharing must be 'personal'",
        ),
        (lambda c: c.connections.create("stripe", {}, name=" "), ValueError, "name"),
        (lambda c: c.connections.get(""), ValueError, "connection id is empty"),
    ],
)
def test_a_call_is_checked_before_anything_is_sent(
    client: Lodol,
    api: FakeAPI,
    call: Callable[[Lodol], object],
    error: type[Exception],
    complaint: str,
) -> None:
    with pytest.raises(error, match=complaint):
        call(client)

    assert api.requests == []


def test_test_reads_and_is_sent_again(
    client: Lodol, api: FakeAPI, clock: FakeClock
) -> None:
    tested = {"outcome": "failed", "message": "Revoked", "tested_at": "2026-10-28"}
    api.queue(respond(502), respond(200, connection_json(last_test=tested)))

    connection = client.connections.test(Connection(id="6a2b", app_id="stripe"))

    assert api.sent() == ("POST", "/connections/6a2b/test", {})
    assert "Idempotency-Key" not in api.last.headers
    assert connection.last_test == ConnectionTest(
        outcome="failed",
        message="Revoked",
        tested_at=dt.datetime(2026, 10, 28, tzinfo=dt.timezone.utc),
    )


def test_delete(client: Lodol, api: FakeAPI, clock: FakeClock) -> None:
    removed = {"id": "6a2b", "deleted": True, "restorable_until": None}
    api.queue(respond(503), respond(200, removed))

    deleted = client.connections.delete("6a2b")

    assert deleted == Deleted(id="6a2b")
    first, second = api.requests
    assert first.method == "DELETE"
    # Lodol takes a key on this delete, so a retry can't remove twice.
    assert first.headers["Idempotency-Key"] == second.headers["Idempotency-Key"]


@pytest.mark.parametrize(
    ("status", "error_type"), [(403, PermissionDeniedError), (404, NotFoundError)]
)
def test_get_refusals(
    client: Lodol, api: FakeAPI, status: int, error_type: type[Exception]
) -> None:
    api.queue(respond(status, {"error": "No"}))

    with pytest.raises(error_type):
        client.connections.get("6a2b")
