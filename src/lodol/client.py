"""The clients: ``Lodol`` for ordinary code, ``AsyncLodol`` for asyncio."""

from __future__ import annotations

import datetime as dt
import enum
from typing import Any, Iterable, Mapping
from urllib.parse import parse_qsl

import httpx2

from lodol._transport import (
    APIRequest,
    APIResponse,
    AsyncAPIClient,
    SyncAPIClient,
    expect_object,
)
from lodol.constants import DEFAULT_MAX_RETRIES, DEFAULT_TIMEOUT
from lodol.models import Me, Usage
from lodol.resources import (
    Actions,
    Approvals,
    Apps,
    AsyncActions,
    AsyncApprovals,
    AsyncApps,
    AsyncConnections,
    AsyncFolders,
    AsyncRuns,
    AsyncTrash,
    AsyncTriggers,
    AsyncValues,
    AsyncWorkflows,
    Connections,
    Folders,
    Runs,
    Trash,
    Triggers,
    Values,
    Workflows,
)


class Lodol(SyncAPIClient):
    """Lodol's Developer API, from Python.

    ``Lodol()`` reads the API key from ``LODOL_API_KEY``. Make one client and
    reuse it: it keeps connections open between calls, and can be shared
    between threads.

    - ``base_url``: where the API is. Defaults to ``LODOL_BASE_URL``, then
      Lodol's cloud. For Lodol Local, ``"http://localhost:3901"``.
    - ``timeout``: seconds a single request may take.
    - ``max_retries``: how many times a request that failed for a passing
      reason (a dropped connection, a rate limit, a server error) is sent
      again. Only requests that can't take effect twice are retried.
    - ``http_client``: an ``httpx2.Client`` of your own, for proxies, custom
      certificates or tests. You close it; the SDK won't.
    """

    workflows: Workflows
    runs: Runs
    approvals: Approvals
    connections: Connections
    values: Values
    folders: Folders
    trash: Trash
    apps: Apps
    actions: Actions
    triggers: Triggers

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        http_client: httpx2.Client | None = None,
    ) -> None:
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            http_client=http_client,
        )
        self.workflows = Workflows(self)
        self.runs = Runs(self)
        self.approvals = Approvals(self)
        self.connections = Connections(self)
        self.values = Values(self)
        self.folders = Folders(self)
        self.trash = Trash(self)
        self.apps = Apps(self)
        self.actions = Actions(self)
        self.triggers = Triggers(self)

    def me(self) -> Me:
        """Who the API key acts for, in which workspace, and what it may do
        (``me.scopes``). Any valid key may ask."""
        return _parse_me(self._send(APIRequest("GET", "/me")))

    def usage(self) -> Usage:
        """This month's runs: how many the plan includes (``limit``; ``None``
        when it doesn't limit them), how many are used and remain, and when
        they come back. Needs a key with the ``executions:read`` scope."""
        return _parse_usage(self._send(APIRequest("GET", "/usage")))

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json: Any = None,
        idempotency_key: str | None = None,
    ) -> Any:
        """Call any Developer API endpoint, for one the SDK doesn't cover yet.

        ``path`` is relative to the API, as in ``"/workflows"``. Returns the
        parsed JSON body; errors raise as they do everywhere else. A write is
        retried only when it carries an ``idempotency_key``.
        """
        return self._send(
            _raw_request(method, path, params, json, idempotency_key)
        ).body


class AsyncLodol(AsyncAPIClient):
    """Lodol's Developer API, from asyncio (or trio) code.

    The same as :class:`Lodol`, with every call awaited and lists looped
    over with ``async for``. ``http_client`` is an ``httpx2.AsyncClient``.
    """

    workflows: AsyncWorkflows
    runs: AsyncRuns
    approvals: AsyncApprovals
    connections: AsyncConnections
    values: AsyncValues
    folders: AsyncFolders
    trash: AsyncTrash
    apps: AsyncApps
    actions: AsyncActions
    triggers: AsyncTriggers

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            http_client=http_client,
        )
        self.workflows = AsyncWorkflows(self)
        self.runs = AsyncRuns(self)
        self.approvals = AsyncApprovals(self)
        self.connections = AsyncConnections(self)
        self.values = AsyncValues(self)
        self.folders = AsyncFolders(self)
        self.trash = AsyncTrash(self)
        self.apps = AsyncApps(self)
        self.actions = AsyncActions(self)
        self.triggers = AsyncTriggers(self)

    async def me(self) -> Me:
        """Who the API key acts for, in which workspace, and what it may do
        (``me.scopes``). Any valid key may ask."""
        return _parse_me(await self._send(APIRequest("GET", "/me")))

    async def usage(self) -> Usage:
        """This month's runs: how many the plan includes (``limit``; ``None``
        when it doesn't limit them), how many are used and remain, and when
        they come back. Needs a key with the ``executions:read`` scope."""
        return _parse_usage(await self._send(APIRequest("GET", "/usage")))

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json: Any = None,
        idempotency_key: str | None = None,
    ) -> Any:
        """Call any Developer API endpoint, for one the SDK doesn't cover yet.

        ``path`` is relative to the API, as in ``"/workflows"``. Returns the
        parsed JSON body; errors raise as they do everywhere else. A write is
        retried only when it carries an ``idempotency_key``.
        """
        response = await self._send(
            _raw_request(method, path, params, json, idempotency_key)
        )
        return response.body


def _parse_me(response: APIResponse) -> Me:
    return Me.from_api(expect_object(response, "GET /me"))


def _parse_usage(response: APIResponse) -> Usage:
    return Usage.from_api(expect_object(response, "GET /usage"))


def _raw_request(
    method: str,
    path: str,
    params: Mapping[str, Any] | None,
    json: Any,
    idempotency_key: str | None,
) -> APIRequest:
    query: dict[str, str | list[str]] | None = None
    if params is not None:
        # httpx replaces a query written in the path with params rather than
        # adding to them, so "/runs?status=failed" with params={"limit": 5}
        # listed every run. The path's own parameters are kept; one params
        # names too is replaced by params'.
        path, _, written = path.partition("?")
        in_path: dict[str, list[str]] = {}
        for key, value in parse_qsl(written, keep_blank_values=True):
            in_path.setdefault(key, []).append(value)
        query = {
            **in_path,
            **{
                key: _query_value(value)
                for key, value in params.items()
                if value is not None
            },
        }
    return APIRequest(
        method.upper(),
        path,
        params=query,
        body=json,
        idempotency_key=idempotency_key,
    )


def _query_value(value: Any) -> str | list[str]:
    if _is_query_list(value):
        # A list repeats the parameter: ?id=a&id=b. A None in it is left
        # out, as a parameter that is None is. Any other collection (a
        # generator, a dict's keys) counts as a list: its repr would be sent,
        # which Lodol can't read.
        return [_query_item(item) for item in value if item is not None]
    return _query_item(value)


def _is_query_list(value: Any) -> bool:
    # Not a set: it has no order, so the same call could be sent differently.
    return isinstance(value, Iterable) and not isinstance(
        value, (str, bytes, bytearray, memoryview, Mapping, set, frozenset)
    )


def _query_item(value: Any) -> str:
    if _is_query_list(value) or isinstance(
        value, (Mapping, set, frozenset, bytes, bytearray, memoryview)
    ):
        # Its Python repr would be sent, which Lodol can't read.
        raise TypeError(
            f"A query parameter can't be a {type(value).__name__}: give text, a "
            "number, true/false, a date, or a list of those"
        )
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        # As ISO 8601, the way the SDK sends them everywhere else: str() puts
        # a space between a datetime's date and time.
        return value.isoformat()
    if isinstance(value, enum.Enum):
        # Its value, as RunStatus.FAILED sends "failed": str() of an enum
        # can give its name ("Color.RED").
        return _query_item(value.value)
    return str(value)
