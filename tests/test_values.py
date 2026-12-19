"""Values: single values and tables, and their rows."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from lodol import ConflictError, Deleted, Lodol, TableRow, Value, Workflow
from tests.conftest import FakeAPI, FakeClock, respond

TABLE = {
    "id": "6a1f",
    "name": "price_list",
    "type": "table",
    "applies_to": "all_workflows",
    "workflows": [],
    "workflows_can_change": False,
    "updated_at": None,
    "columns": ["item", "price"],
    "row_count": 3,
}
COUNT = {
    "id": "6a20",
    "name": "count",
    "type": "number",
    "applies_to": "chosen_workflows",
    "workflows": [{"id": "665f", "name": "Monthly report"}],
    "workflows_can_change": True,
    "updated_at": "2026-10-28T09:00:00+00:00",
    "value": 3,
}


def test_list(client: Lodol, api: FakeAPI) -> None:
    listed = {k: v for k, v in COUNT.items() if k != "value"}
    api.queue(
        respond(200, {"values": [listed], "next_cursor": "1"}),
        respond(200, {"values": [TABLE], "next_cursor": None}),
    )

    values = list(client.values.list(search="c"))

    assert api.sent(0) == ("GET", "/values", {"search": "c", "limit": "100"})
    assert api.sent(1)[2]["cursor"] == "1"
    assert [v.name for v in values] == ["count", "price_list"]
    assert values[0].value is None and values[0].workflow_ids == ["665f"]
    assert values[1].is_table and values[1].row_count == 3
    assert "by name" in repr(client.values.list())


def test_get(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(200, COUNT))

    count = client.values.get("6a20")

    assert api.sent() == ("GET", "/values/6a20", {})
    assert count.value == 3 and count.type == "number" and not count.is_table


def test_rows(client: Lodol, api: FakeAPI) -> None:
    def page(first: int, last: int, cursor: str | None) -> dict[str, object]:
        rows = [{"index": i, "data": {"n": i}} for i in range(first, last)]
        return {"rows": rows, "next_cursor": cursor}

    api.queue(respond(200, page(0, 2, "2")), respond(200, page(2, 3, None)))

    rows = list(client.values.rows(Value(id="6a1f", name="price_list")))

    assert rows == [TableRow(index=i, data={"n": i}) for i in range(3)]
    assert api.sent(0) == ("GET", "/values/6a1f/rows", {"limit": "100"})
    assert api.sent(1)[2] == {"limit": "100", "cursor": "2"}


def test_a_table_needs_a_column(client: Lodol, api: FakeAPI) -> None:
    with pytest.raises(ValueError, match="columns is empty"):
        client.values.create("prices", columns=[])

    assert not api.requests


def test_create(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(201, COUNT), respond(201, {**TABLE, "row_count": 0}))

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


def test_create_one_that_holds_nothing(client: Lodol, api: FakeAPI) -> None:
    """None is a value it can hold, not the value left out."""
    api.queue(respond(201, {**COUNT, "value": None, "type": "null"}))

    empty = client.values.create("count", None)

    assert api.body(0)["value"] is None
    assert empty.value is None and empty.type is None


def test_create_needs_a_value_or_columns(client: Lodol, api: FakeAPI) -> None:
    with pytest.raises(ValueError, match="Give the value it holds"):
        client.values.create("count")
    with pytest.raises(ValueError, match="not both"):
        client.values.create("count", None, columns=["a"])

    assert not api.requests


def test_set_update_and_delete(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(200, {**COUNT, "value": 4}),
        respond(200, COUNT),
        respond(200, {"id": "6a20", "deleted": True, "restorable_until": None}),
    )

    assert client.values.set("6a20", 4).value == 4
    updated = client.values.update(
        "6a20", workflows=["665f"], workflows_can_change=False
    )
    deleted = client.values.delete(updated)

    assert api.sent(0)[:2] == ("PATCH", "/values/6a20")
    assert api.body(0) == {"value": 4}
    assert api.body(1) == {
        "applies_to": "chosen_workflows",
        "workflow_ids": ["665f"],
        "workflows_can_change": False,
    }
    assert updated.workflow_ids == ["665f"]
    assert api.sent(2)[:2] == ("DELETE", "/values/6a20")
    assert api.requests[2].headers["Idempotency-Key"].startswith("lodol-value-delete-")
    assert deleted == Deleted(id="6a20")


def test_changing_rows(client: Lodol, api: FakeAPI, clock: FakeClock) -> None:
    api.queue(
        respond(201, TABLE),
        respond(503),
        respond(200, {"index": 1, "data": {"item": "cake", "price": 7}}),
        respond(200, {"index": 1, "deleted": True, "restorable_until": None}),
    )
    cake = TableRow(index=1, data={"item": "cake", "price": 6})

    added = client.values.add_rows("6a1f", [{"item": "pie", "price": 5}])
    replaced = client.values.replace_row("6a1f", cake, {"item": "cake", "price": 7})
    client.values.remove_row("6a1f", replaced)

    assert api.sent(0)[:2] == ("POST", "/values/6a1f/rows")
    assert api.body(0) == {"rows": [{"item": "pie", "price": 5}]}
    assert added.row_count == 3
    assert api.sent(2)[:2] == ("PUT", "/values/6a1f/rows/1")
    assert api.body(2) == {"current": cake.data, "row": {"item": "cake", "price": 7}}
    # The replace was sent again, under its key.
    assert (
        api.requests[1].headers["Idempotency-Key"]
        == api.requests[2].headers["Idempotency-Key"]
    )
    assert replaced == TableRow(index=1, data={"item": "cake", "price": 7})
    assert api.sent(3)[:2] == ("DELETE", "/values/6a1f/rows/1")
    assert api.body(3) == {"current": {"item": "cake", "price": 7}}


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
        client.values.remove_row("6a1f", TableRow(index=0, data={"item": "tea"}))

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
        (lambda c: c.values.delete(""), ValueError, "value id is empty"),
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


def test_a_value_holding_nothing_has_no_type(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(200, {**COUNT, "type": "null", "value": None}))

    value = client.values.get("6a20")

    assert value.type is None
    assert value.value is None
