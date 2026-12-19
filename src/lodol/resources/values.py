"""Values: what workflows keep between runs, which they read as
``@values.NAME``: single values, and tables of rows.

A key reaches the Values the member who made it may see, and changes them
under the same rules as in Lodol. Reading needs the ``values:read`` scope,
changing ``values:write``, and deleting ``values:delete``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal, Mapping, Sequence

from lodol._transport import (
    APIRequest,
    APIResponse,
    encode_json,
    expect_object,
    new_idempotency_key,
    path_id,
)
from lodol.models import Deleted, TableRow, Value
from lodol.pagination import AsyncPaginator, Paginator, check_limit
from lodol.resources._common import list_request, object_id, parse_page, text
from lodol.resources.workflows import WorkflowRef, _workflow_id


class _NotGiven:
    """``value`` left out, which ``None`` can't mean: a Value can hold
    nothing."""

    def __repr__(self) -> str:
        return "NOT_GIVEN"


NOT_GIVEN: Any = _NotGiven()

if TYPE_CHECKING:  # pragma: no cover - only for type hints
    from lodol.client import AsyncLodol, Lodol

ValueRef = str | Value
Workflows = Sequence[WorkflowRef] | Literal["all"]


class Values:
    """What workflows keep between runs."""

    def __init__(self, client: Lodol) -> None:
        self._client = client

    def list(
        self, *, search: str | None = None, limit: int | None = None
    ) -> Paginator[Value]:
        """The workspace's Values the key's member may see, by name:
        those whose name contains ``search``, if given. A listed table has
        its ``columns`` and ``row_count``; a single value's ``value`` is
        left out (``values.get`` has it). A list shortens ``columns`` (up to
        12, each cut to 40 characters) and ``workflow_ids`` (up to 5):
        ``values.get`` gives them in full. Secrets aren't listed. Loop over the result;
        pages are fetched as you go, and ``limit`` stops after that many.
        """
        query = None if search is None else text(search, "search").strip()
        limit = check_limit(limit)

        def fetch_page(cursor: str | None, size: int) -> tuple[list[Value], str | None]:
            response = self._client._send(_list_request(query, cursor, size))
            return _parse_page(response)

        return Paginator(fetch_page, limit=limit, noun="values", order="by name")

    def rows(self, table: ValueRef, *, limit: int | None = None) -> Paginator[TableRow]:
        """Every row of a table, in order, fetched as you loop.
        ``limit`` stops after that many."""
        table_id = _value_id(table)
        limit = check_limit(limit)

        def fetch_page(
            cursor: str | None, size: int
        ) -> tuple[list[TableRow], str | None]:
            request = list_request(
                f"/values/{path_id(table_id)}/rows", {}, cursor, size
            )
            return _parse_rows(self._client._send(request))

        return Paginator(fetch_page, limit=limit, noun="rows", order="in order")

    def get(self, value: ValueRef) -> Value:
        """A Value, with what it holds: a single value's ``value``, or a
        table's ``columns`` and ``row_count`` (``values.rows`` lists its
        rows)."""
        response = self._client._send(_get_request(value))
        return _parse_one(response)

    def create(
        self,
        name: str,
        value: Any = NOT_GIVEN,
        *,
        columns: Sequence[str] | None = None,
        workflows: Workflows = "all",
        workflows_can_change: bool = False,
    ) -> Value:
        """Add a Value, which workflows read as ``@values.NAME``.

        ``name`` is letters, numbers and underscores, not starting with a
        number, and can't be changed later. Give ``value`` for a single
        value (text, a number, true or false, a list, a dict, or ``None``
        for one that holds nothing yet), or ``columns`` alone to start an
        empty table. ``workflows`` is
        ``"all"`` (every workflow can read it) or the workflows that can.
        ``workflows_can_change`` lets running workflows change it as well as
        read it, such as a counter they add to.

        A name already taken is refused with ``BadRequestError``. A retried
        request never adds it twice.
        """
        response = self._client._send(
            _create_request(name, value, columns, workflows, workflows_can_change)
        )
        return _parse_one(response)

    def set(self, value: ValueRef, new: Any) -> Value:
        """Replace all a Value holds with ``new`` (for a table, a list of
        rows, each a dict of column to cell). To change one row of a table,
        use ``values.replace_row``. A retried request never sets it twice.
        """
        response = self._client._send(_patch_request(value, {"value": new}))
        return _parse_one(response)

    def update(
        self,
        value: ValueRef,
        *,
        workflows: Workflows | None = None,
        workflows_can_change: bool | None = None,
    ) -> Value:
        """Change which workflows can read a Value (``workflows``: ``"all"``,
        or the workflows that can) and whether they may change it
        (``workflows_can_change``). What's left out stays as it is."""
        response = self._client._send(
            _update_request(value, workflows, workflows_can_change)
        )
        return _parse_one(response)

    def add_rows(self, table: ValueRef, rows: Sequence[Mapping[str, Any]]) -> Value:
        """Add rows after a table's others, in order: each a dict of column
        to cell, such as ``{"Name": "Ada", "Paid": True}``. A column the
        table doesn't have yet is added. Up to 50 at a time. The table comes
        back with its ``columns`` and ``row_count``; a retried request never
        adds them twice."""
        response = self._client._send(_add_rows_request(table, rows))
        return _parse_one(response)

    def replace_row(
        self, table: ValueRef, row: TableRow, new: Mapping[str, Any]
    ) -> TableRow:
        """Replace one row of a table with ``new``. ``row`` is the row as
        ``values.rows`` gave it: if someone has changed it
        since, it is left as it is: ``ConflictError`` with code
        ``"row_changed"``, so read the table again. Returns the row as it
        now is."""
        response = self._client._send(_replace_row_request(table, row, new))
        return _parse_row(response)

    def remove_row(self, table: ValueRef, row: TableRow) -> None:
        """Remove one row of a table, given as ``values.rows``
        gave it. The rows after it move up. A row someone
        has changed since is left: ``ConflictError`` with code
        ``"row_changed"``."""
        response = self._client._send(_remove_row_request(table, row))
        expect_object(response, "DELETE /values/{id}/rows/{index}")

    def delete(self, value: ValueRef) -> Deleted:
        """Delete a Value, for good: it can't be restored. Needs a key with the
        ``values:delete`` scope, which isn't ticked by default. A retried
        request never deletes twice."""
        response = self._client._send(_delete_request(value))
        return Deleted.from_api(expect_object(response, "DELETE /values/{id}"))


class AsyncValues:
    """What workflows keep between runs."""

    def __init__(self, client: AsyncLodol) -> None:
        self._client = client

    def list(
        self, *, search: str | None = None, limit: int | None = None
    ) -> AsyncPaginator[Value]:
        """The workspace's Values the key's member may see, by name:
        those whose name contains ``search``, if given. A listed table has
        its ``columns`` and ``row_count``; a single value's ``value`` is
        left out (``values.get`` has it). A list shortens ``columns`` (up to
        12, each cut to 40 characters) and ``workflow_ids`` (up to 5):
        ``values.get`` gives them in full. Secrets aren't listed. Loop over the result with ``async for``;
        pages are fetched as you go, and ``limit`` stops after that many.
        """
        query = None if search is None else text(search, "search").strip()
        limit = check_limit(limit)

        async def fetch_page(
            cursor: str | None, size: int
        ) -> tuple[list[Value], str | None]:
            response = await self._client._send(_list_request(query, cursor, size))
            return _parse_page(response)

        return AsyncPaginator(fetch_page, limit=limit, noun="values", order="by name")

    def rows(
        self, table: ValueRef, *, limit: int | None = None
    ) -> AsyncPaginator[TableRow]:
        """Every row of a table, in order, fetched as you loop with ``async for``.
        ``limit`` stops after that many."""
        table_id = _value_id(table)
        limit = check_limit(limit)

        async def fetch_page(
            cursor: str | None, size: int
        ) -> tuple[list[TableRow], str | None]:
            request = list_request(
                f"/values/{path_id(table_id)}/rows", {}, cursor, size
            )
            return _parse_rows(await self._client._send(request))

        return AsyncPaginator(fetch_page, limit=limit, noun="rows", order="in order")

    async def get(self, value: ValueRef) -> Value:
        """A Value, with what it holds: a single value's ``value``, or a
        table's ``columns`` and ``row_count`` (``values.rows`` lists its
        rows)."""
        response = await self._client._send(_get_request(value))
        return _parse_one(response)

    async def create(
        self,
        name: str,
        value: Any = NOT_GIVEN,
        *,
        columns: Sequence[str] | None = None,
        workflows: Workflows = "all",
        workflows_can_change: bool = False,
    ) -> Value:
        """Add a Value, which workflows read as ``@values.NAME``.

        ``name`` is letters, numbers and underscores, not starting with a
        number, and can't be changed later. Give ``value`` for a single
        value (text, a number, true or false, a list, a dict, or ``None``
        for one that holds nothing yet), or ``columns`` alone to start an
        empty table. ``workflows`` is
        ``"all"`` (every workflow can read it) or the workflows that can.
        ``workflows_can_change`` lets running workflows change it as well as
        read it, such as a counter they add to.

        A name already taken is refused with ``BadRequestError``. A retried
        request never adds it twice.
        """
        response = await self._client._send(
            _create_request(name, value, columns, workflows, workflows_can_change)
        )
        return _parse_one(response)

    async def set(self, value: ValueRef, new: Any) -> Value:
        """Replace all a Value holds with ``new`` (for a table, a list of
        rows, each a dict of column to cell). To change one row of a table,
        use ``values.replace_row``. A retried request never sets it twice.
        """
        response = await self._client._send(_patch_request(value, {"value": new}))
        return _parse_one(response)

    async def update(
        self,
        value: ValueRef,
        *,
        workflows: Workflows | None = None,
        workflows_can_change: bool | None = None,
    ) -> Value:
        """Change which workflows can read a Value (``workflows``: ``"all"``,
        or the workflows that can) and whether they may change it
        (``workflows_can_change``). What's left out stays as it is."""
        response = await self._client._send(
            _update_request(value, workflows, workflows_can_change)
        )
        return _parse_one(response)

    async def add_rows(
        self, table: ValueRef, rows: Sequence[Mapping[str, Any]]
    ) -> Value:
        """Add rows after a table's others, in order: each a dict of column
        to cell, such as ``{"Name": "Ada", "Paid": True}``. A column the
        table doesn't have yet is added. Up to 50 at a time. The table comes
        back with its ``columns`` and ``row_count``; a retried request never
        adds them twice."""
        response = await self._client._send(_add_rows_request(table, rows))
        return _parse_one(response)

    async def replace_row(
        self, table: ValueRef, row: TableRow, new: Mapping[str, Any]
    ) -> TableRow:
        """Replace one row of a table with ``new``. ``row`` is the row as
        ``values.rows`` gave it: if someone has changed it
        since, it is left as it is: ``ConflictError`` with code
        ``"row_changed"``, so read the table again. Returns the row as it
        now is."""
        response = await self._client._send(_replace_row_request(table, row, new))
        return _parse_row(response)

    async def remove_row(self, table: ValueRef, row: TableRow) -> None:
        """Remove one row of a table, given as ``values.rows``
        gave it. The rows after it move up. A row someone
        has changed since is left: ``ConflictError`` with code
        ``"row_changed"``."""
        response = await self._client._send(_remove_row_request(table, row))
        expect_object(response, "DELETE /values/{id}/rows/{index}")

    async def delete(self, value: ValueRef) -> Deleted:
        """Delete a Value, for good: it can't be restored. Needs a key with the
        ``values:delete`` scope, which isn't ticked by default. A retried
        request never deletes twice."""
        response = await self._client._send(_delete_request(value))
        return Deleted.from_api(expect_object(response, "DELETE /values/{id}"))


def _value_id(value: ValueRef) -> str:
    return object_id(value, Value, "value")


def _path(value: ValueRef, *rest: str) -> str:
    return "/".join(["/values", path_id(_value_id(value)), *rest])


def _list_request(query: str | None, cursor: str | None, size: int) -> APIRequest:
    filters = {"search": query} if query else {}
    return list_request("/values", filters, cursor, size)


def _parse_page(response: APIResponse) -> tuple[list[Value], str | None]:
    return parse_page(response, "GET /values", "values", Value.from_api)


def _get_request(value: ValueRef) -> APIRequest:
    return APIRequest("GET", _path(value))


def _parse_one(response: APIResponse) -> Value:
    return Value.from_api(expect_object(response, "/values/{id}"))


def _parse_rows(response: APIResponse) -> tuple[list[TableRow], str | None]:
    return parse_page(response, "GET /values/{id}/rows", "rows", TableRow.from_api)


def _parse_row(response: APIResponse) -> TableRow:
    return TableRow.from_api(expect_object(response, "PUT /values/{id}/rows/{index}"))


def _delete_request(value: ValueRef) -> APIRequest:
    return APIRequest(
        "DELETE",
        _path(value),
        idempotency_key=new_idempotency_key("value-delete"),
    )


def _content(value: Any, name: str) -> Any:
    try:
        encode_json(value)
    except (TypeError, ValueError) as exc:
        raise TypeError(f"{name}: {exc}") from None
    return value


def _workflows(workflows: Workflows) -> dict[str, Any]:
    if workflows == "all":
        return {"applies_to": "all_workflows"}
    if isinstance(workflows, str) or not isinstance(workflows, (list, tuple)):
        raise TypeError(
            'workflows must be "all", or a list of the workflows that can read '
            f"it, not {type(workflows).__name__}"
        )
    if not workflows:
        raise ValueError('workflows is empty: give "all", or at least one workflow')
    return {
        "applies_to": "chosen_workflows",
        "workflow_ids": [_workflow_id(workflow) for workflow in workflows],
    }


def _create_request(
    name: str,
    value: Any,
    columns: Sequence[str] | None,
    workflows: Workflows,
    workflows_can_change: bool,
) -> APIRequest:
    body: dict[str, Any] = {"name": text(name, "name"), **_workflows(workflows)}
    if columns is not None:
        if value is not NOT_GIVEN:
            raise ValueError(
                "Give value, or columns to start an empty table, not both: "
                "add a table's rows with values.add_rows"
            )
        if isinstance(columns, str) or not isinstance(columns, (list, tuple)):
            raise TypeError("columns must be a list of column names")
        if not columns:
            raise ValueError("columns is empty: a table needs at least one column")
        body["columns"] = [text(column, "Each column") for column in columns]
    elif value is NOT_GIVEN:
        raise ValueError("Give the value it holds, or columns to start a table")
    else:
        body["value"] = _content(value, "value")
    if not isinstance(workflows_can_change, bool):
        raise TypeError("workflows_can_change must be True or False")
    body["workflows_can_change"] = workflows_can_change
    return APIRequest(
        "POST",
        "/values",
        body=body,
        idempotency_key=new_idempotency_key("value-create"),
    )


def _patch_request(value: ValueRef, body: dict[str, Any]) -> APIRequest:
    if "value" in body:
        _content(body["value"], "new")
    return APIRequest(
        "PATCH",
        _path(value),
        body=body,
        idempotency_key=new_idempotency_key("value-update"),
    )


def _update_request(
    value: ValueRef,
    workflows: Workflows | None,
    workflows_can_change: bool | None,
) -> APIRequest:
    body: dict[str, Any] = {}
    if workflows is not None:
        body.update(_workflows(workflows))
    if workflows_can_change is not None:
        if not isinstance(workflows_can_change, bool):
            raise TypeError("workflows_can_change must be True or False")
        body["workflows_can_change"] = workflows_can_change
    if not body:
        raise ValueError(
            "Nothing to change: give workflows or workflows_can_change (to "
            "change what it holds, use values.set)"
        )
    return _patch_request(value, body)


def _row(row: Mapping[str, Any], name: str) -> dict[str, Any]:
    if not isinstance(row, Mapping):
        raise TypeError(
            f"{name} must be a dict of column to cell, not {type(row).__name__}"
        )
    return dict(_content(dict(row), name))


def _table_row(row: TableRow) -> TableRow:
    if not isinstance(row, TableRow):
        raise TypeError(
            "row must be the TableRow values.rows gave, not "
            f"{type(row).__name__}, so a row changed since can be told apart"
        )
    return row


def _add_rows_request(table: ValueRef, rows: Sequence[Mapping[str, Any]]) -> APIRequest:
    if isinstance(rows, Mapping) or not isinstance(rows, (list, tuple)):
        raise TypeError("rows must be a list of rows, each a dict of column to cell")
    if not rows:
        raise ValueError("rows is empty: give at least one row to add")
    return APIRequest(
        "POST",
        _path(table, "rows"),
        body={"rows": [_row(row, f"rows[{i}]") for i, row in enumerate(rows)]},
        idempotency_key=new_idempotency_key("value-add-rows"),
    )


def _replace_row_request(
    table: ValueRef, row: TableRow, new: Mapping[str, Any]
) -> APIRequest:
    current = _table_row(row)
    return APIRequest(
        "PUT",
        _path(table, "rows", str(current.index)),
        body={"current": current.data, "row": _row(new, "new")},
        idempotency_key=new_idempotency_key("value-replace-row"),
    )


def _remove_row_request(table: ValueRef, row: TableRow) -> APIRequest:
    current = _table_row(row)
    # Lodol takes an Idempotency-Key here, so a retry replays the first
    # answer rather than finding the rows moved up.
    return APIRequest(
        "DELETE",
        _path(table, "rows", str(current.index)),
        body={"current": current.data},
        idempotency_key=new_idempotency_key("value-remove-row"),
    )
