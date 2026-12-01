"""Values: single values and tables, and their rows."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from lodol import ConflictError, Lodol, TableRow, Value, Workflow
from tests.conftest import FakeAPI, FakeClock, respond

TABLE = {
    "value_id": "6a1f",
    "name": "price_list",
    "kind": "table",
    "applies_to": "all_workflows",
    "workflows_can_change": False,
    "row_count": 3,
    "columns": ["item", "price"],
}


def test_list_pages_by_offset(client: Lodol, api: FakeAPI) -> None:
    count = {"value_id": "6a20", "name": "count", "kind": "number", "preview": "3"}
    secret = {"name": "stripe_key", "kind": "secret"}
    api.queue(
        respond(200, {"values": [count, secret], "next_offset": 2}),
        respond(200, {"values": [TABLE]}),
    )

    values = list(client.values.list(search="c"))

    assert api.sent(0) == (
        "GET",
        "/values",
        {"limit": "100", "offset": "0", "query": "c"},
    )
    assert api.sent(1)[2]["offset"] == "2"
    assert [v.name for v in values] == ["count", "stripe_key", "price_list"]
    assert values[0].preview == "3" and values[0].value is None
    # A secret is listed by name alone.
    assert values[1].id == "" and values[1].kind == "secret"
    assert values[2].is_table and values[2].row_count == 3 and values[2].rows is None
    assert "by name" in repr(client.values.list())


def test_get_a_table(client: Lodol, api: FakeAPI) -> None:
    rows = [{"index": 0, "row": {"item": "tea", "price": 4}}]
    api.queue(respond(200, {**TABLE, "rows": rows, "next_row_offset": 1}))

    table = client.values.get("6a1f")

    assert api.sent() == ("GET", "/values/6a1f", {})
    assert table.rows == [TableRow(index=0, row={"item": "tea", "price": 4})]


def test_rows_go_through_every_page(client: Lodol, api: FakeAPI) -> None:
    def page(first: int, last: int, more: bool) -> dict[str, object]:
        rows = [{"index": i, "row": {"n": i}} for i in range(first, last)]
        return {**TABLE, "rows": rows, **({"next_row_offset": last} if more else {})}

    api.queue(respond(200, page(0, 2, True)), respond(200, page(2, 3, False)))

    rows = list(client.values.rows(Value(id="6a1f", name="price_list")))

    assert [row.index for row in rows] == [0, 1, 2]
    assert api.sent(0)[2] == {"row_limit": "100"}
    assert api.sent(1)[2] == {"row_offset": "2", "row_limit": "100"}


def test_create(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            201, {"value_id": "6a20", "name": "count", "kind": "number", "value": 3}
        ),
        respond(201, {**TABLE, "row_count": 0}),
    )

    count = client.values.create("count", 3, workflows_can_change=True)
    table = client.values.create(
        "price_list",
        columns=["item", "price"],
        workflows=[Workflow(id="665f", name="x")],
    )

    assert api.body(0) == {
        "name": "count",
        "applies_to": "all_workflows",
        "value": 3,
        "workflows_can_change": True,
    }
    assert api.body(1) == {
        "name": "price_list",
        "applies_to": "chosen_workflows",
        "workflow_ids": ["665f"],
        "columns": ["item", "price"],
        "workflows_can_change": False,
    }
    assert api.requests[0].headers["Idempotency-Key"].startswith("lodol-value-create-")
    assert count.value == 3 and table.row_count == 0


def test_set_and_update(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(200, {"value_id": "6a20", "name": "count", "value": 4}),
        respond(
            200,
            {
                "value_id": "6a20",
                "name": "count",
                "applies_to": "chosen_workflows",
                "workflows": [{"workflow_id": "665f", "name": "Monthly report"}],
            },
        ),
    )

    assert client.values.set("6a20", 4).value == 4
    updated = client.values.update(
        "6a20", workflows=["665f"], workflows_can_change=False
    )

    assert api.sent(0)[:2] == ("PATCH", "/values/6a20")
    assert api.body(0) == {"value": 4}
    assert api.body(1) == {
        "applies_to": "chosen_workflows",
        "workflow_ids": ["665f"],
        "workflows_can_change": False,
    }
    assert updated.workflow_ids == ["665f"]


def test_rows(client: Lodol, api: FakeAPI, clock: FakeClock) -> None:
    summary = {"value_id": "6a1f", "name": "price_list", "row_count": 3}
    api.queue(
        respond(201, {**summary, "added": 1}),
        respond(503),
        respond(200, summary),
        respond(200, {**summary, "row_count": 2}),
    )
    cake = TableRow(index=1, row={"item": "cake", "price": 6})

    client.values.add_rows("6a1f", [{"item": "pie", "price": 5}])
    client.values.replace_row("6a1f", cake, {"item": "cake", "price": 7})
    removed = client.values.remove_row("6a1f", cake)

    assert api.sent(0)[:2] == ("POST", "/values/6a1f/rows")
    assert api.body(0) == {"rows": [{"item": "pie", "price": 5}]}
    assert api.sent(2)[:2] == ("PUT", "/values/6a1f/rows/1")
    assert api.body(2) == {"current": cake.row, "row": {"item": "cake", "price": 7}}
    # The replace was sent again, under its key.
    assert (
        api.requests[1].headers["Idempotency-Key"]
        == api.requests[2].headers["Idempotency-Key"]
    )
    assert api.sent(3)[:2] == ("DELETE", "/values/6a1f/rows/1")
    assert api.body(3) == {"current": cake.row}
    assert (
        api.requests[3].headers["Idempotency-Key"].startswith("lodol-value-remove-row-")
    )
    assert removed.row_count == 2


def test_a_row_changed_since_it_was_read(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            409,
            {
                "error": "That row has changed since you read it.",
                "error_code": "row_changed",
            },
        )
    )

    with pytest.raises(ConflictError, match="changed since you read it") as refused:
        client.values.remove_row("6a1f", TableRow(index=0, row={"item": "tea"}))

    assert refused.value.code == "row_changed"


@pytest.mark.parametrize(
    ("call", "error", "complaint"),
    [
        (lambda c: c.values.create("x"), ValueError, "Give the value"),
        (lambda c: c.values.create("x", 1, columns=["a"]), ValueError, "not both"),
        (lambda c: c.values.create("x", {1, 2}), TypeError, "a set can't be sent"),
        (lambda c: c.values.create("x", 1, workflows=[]), ValueError, "empty"),
        (lambda c: c.values.create("x", 1, workflows="665f"), TypeError, "workflows"),
        (lambda c: c.values.update("6a20"), ValueError, "Nothing to change"),
        (lambda c: c.values.add_rows("6a1f", []), ValueError, "rows is empty"),
        (lambda c: c.values.add_rows("6a1f", {"a": 1}), TypeError, "list of rows"),
        (lambda c: c.values.remove_row("6a1f", 0), TypeError, "TableRow"),
        (
            lambda c: c.values.get(Value(id="", name="stripe_key", kind="secret")),
            ValueError,
            "value id is empty",
        ),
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
