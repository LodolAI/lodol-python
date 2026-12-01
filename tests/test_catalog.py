"""The catalog: apps, actions and triggers; and who the key is, and usage."""

from __future__ import annotations

import datetime as dt

import pytest

from lodol import Action, Credential, Lodol, Me, NotFoundError, Trigger, Usage
from tests.conftest import FakeAPI, respond


def test_search_apps(client: Lodol, api: FakeAPI) -> None:
    app = {
        "id": "stripe",
        "display_name": "Stripe",
        "description": "Take payments.",
        "categories": ["Payments & Billing"],
        "connected": False,
    }
    api.queue(respond(200, {"apps": [app], "integrations_to_connect": []}))

    (found,) = client.apps.search(" stripe ", limit=3)

    assert api.sent() == ("GET", "/apps", {"search": "stripe", "limit": "3"})
    assert found.name == "Stripe" and found.connected is False
    # Searching doesn't say how it connects.
    assert found.connects is None and found.credentials is None


def test_how_an_app_connects(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            200,
            {
                "id": "acme_erp",
                "name": "Acme ERP",
                "connects": "with_credentials",
                "credentials": [
                    {"id": "apiKey", "label": "API key", "required": True, "hint": ""},
                    {
                        "id": "region",
                        "label": "Region",
                        "required": False,
                        "options": [{"value": "eu", "label": "Europe"}],
                    },
                ],
            },
        ),
        respond(
            200,
            {
                "id": "gmail",
                "name": "Gmail",
                "connects": "by_signing_in",
                "credentials": [],
                "connect_url": "https://app.lodol.com/apps",
            },
        ),
    )

    erp = client.apps.get("acme_erp")
    gmail = client.apps.get("gmail")

    assert api.sent(0)[1] == "/apps/acme_erp"
    assert erp.credentials == [
        Credential(id="apiKey", label="API key"),
        Credential(
            id="region",
            label="Region",
            required=False,
            options=[{"value": "eu", "label": "Europe"}],
        ),
    ]
    assert gmail.connects == "by_signing_in" and gmail.credentials == []
    assert gmail.connect_url == "https://app.lodol.com/apps"


def test_an_apps_actions(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            200,
            {
                "app": "stripe",
                "display_name": "Stripe",
                "actions": [
                    {
                        "id": "stripe_create_coupon",
                        "description": "Make a coupon.",
                        "parameters": ["percent_off", "duration"],
                    }
                ],
            },
        )
    )

    (action,) = client.apps.actions("stripe")

    assert action == Action(
        id="stripe_create_coupon",
        app="stripe",
        app_name="Stripe",
        description="Make a coupon.",
        parameters=["percent_off", "duration"],
    )


def test_an_action_in_full(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            200,
            {
                "id": "stripe_create_coupon",
                "application": "Stripe",
                "path": "/actions/library/stripe/create-coupon",
                "parameters": [{"name": "percent_off", "type": "number"}],
            },
        ),
        respond(
            404,
            {
                "error": "No action with id 'stripe_create_cupon'. Did you mean "
                "stripe_create_coupon?",
                "error_code": "not_found",
            },
        ),
    )

    action = client.actions.get("stripe_create_coupon")
    with pytest.raises(NotFoundError, match="Did you mean stripe_create_coupon"):
        client.actions.get("stripe_create_cupon")

    assert action.path == "/actions/library/stripe/create-coupon"
    assert action.parameters == ["percent_off"]
    assert action.raw["parameters"][0]["type"] == "number"


def test_triggers(client: Lodol, api: FakeAPI) -> None:
    trigger = {
        "id": "stripe_new_payment_trigger",
        "display_name": "New payment",
        "params": [{"name": "status", "arg_index": 0}],
        "output": {"amount": "In cents."},
    }
    api.queue(respond(200, {"triggers": [trigger]}), respond(200, trigger))

    (found,) = client.triggers.search("new payment")
    again = client.triggers.get(found)

    assert api.sent(1)[1] == "/triggers/stripe_new_payment_trigger"
    assert (
        again
        == found
        == Trigger(
            id="stripe_new_payment_trigger",
            name="New payment",
            parameters=["status"],
            outputs={"amount": "In cents."},
        )
    )


@pytest.mark.parametrize("limit", [0, 26, True])
def test_a_search_is_checked_before_anything_is_sent(
    client: Lodol, api: FakeAPI, limit: int
) -> None:
    with pytest.raises(ValueError, match="limit"):
        client.actions.search("send", limit=limit)
    with pytest.raises(ValueError, match="query is empty"):
        client.apps.search(" ")

    assert api.requests == []


def test_me(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            200,
            {
                "workspace": {"id": "5f0a", "name": "Acme", "handle": "acme"},
                "member": {"id": "u1", "name": "Ada", "email": "ada@acme.test"},
                "key": {
                    "name": "Reports",
                    "prefix": "sk_live_3zzc",
                    "scopes": ["workflows:read", "executions:read"],
                    "expires_at": "2027-01-01T00:00:00+00:00",
                },
            },
        )
    )

    me = client.me()

    assert api.sent() == ("GET", "/me", {})
    assert me == Me(
        workspace_id="5f0a",
        workspace_name="Acme",
        workspace_handle="acme",
        member_id="u1",
        member_name="Ada",
        member_email="ada@acme.test",
        key_name="Reports",
        key_prefix="sk_live_3zzc",
        scopes=("workflows:read", "executions:read"),
        key_expires_at=dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc),
    )


def test_usage(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            200,
            {
                "runs": {
                    "used": 40,
                    "included_each_month": 1000,
                    "left": 960,
                    "resets_at": "2026-11-01T00:00:00-07:00",
                }
            },
        ),
        respond(200, {"runs": {"monthly_limit": None, "note": "Unlimited."}}),
    )

    limited = client.usage()
    unlimited = client.usage()

    assert limited.limit == 1000 and limited.used == 40 and limited.left == 960
    assert (
        limited.resets_at is not None
        and limited.resets_at.utcoffset() == dt.timedelta(hours=-7)
    )
    assert unlimited == Usage()
