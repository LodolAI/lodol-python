"""Connections: the apps a workspace is connected to, and connecting more.

A connection is one signed-in account or saved key for an app, such as the
workspace's Stripe key or someone's own Gmail. A key reaches the connections
the member who made it may use, as that member sees them on the Apps page,
and changes them under the same rules: a connection of your own takes the
Run workflows permission, one shared with the workspace the Manage apps
permission. ``apps.get(app)`` says how an app connects, and which
credentials it takes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Mapping

from lodol._transport import (
    APIRequest,
    APIResponse,
    expect_list,
    expect_object,
    new_idempotency_key,
    path_id,
)
from lodol.models import App, Connection, DeletedConnection
from lodol.resources._common import object_id, text

if TYPE_CHECKING:  # pragma: no cover - only for type hints
    from lodol.client import AsyncLodol, Lodol

ConnectionRef = str | Connection
AppRef = str | App

# Who may use a connection, as it can be set through the API. Sharing with
# particular roles is set in Lodol.
_SHARING = ("personal", "workspace")


class Connections:
    """The workspace's connections to apps."""

    def __init__(self, client: Lodol) -> None:
        self._client = client

    def list(self, *, app: AppRef | None = None) -> list[Connection]:
        """The connections the key's member may use, newest first; ``app``
        keeps one app's. ``connection.in_use`` marks the one their runs use
        for its app. Needs a key with the ``connections:read`` scope."""
        return _parse_list(self._client._send(_list_request(app)))

    def get(self, connection: ConnectionRef) -> Connection:
        """A connection as it is now. One the key's member can't use (a
        teammate's own) raises ``NotFoundError``, as one that doesn't exist
        does."""
        return _parse_one(self._client._send(_get_request(connection)))

    def create(
        self,
        app: AppRef,
        credentials: Mapping[str, Any],
        *,
        name: str | None = None,
        sharing: str | None = None,
    ) -> Connection:
        """Connect an app that takes a key or other credentials.

        ``credentials`` gives each credential the app takes, by id, as
        ``apps.get(app).credentials`` lists them. Lodol asks the app whether
        it accepts them first, and saves nothing if it doesn't:
        ``BadRequestError`` with code ``"credentials_rejected"``. An app you
        connect by signing in can't be connected this way: it raises
        ``ConnectInBrowserError`` (a ``BadRequestError``, code
        ``"connect_in_browser"``), whose ``connect_url`` says where a person
        connects it. ``sharing`` is
        ``"personal"`` (only your own runs use it) or ``"workspace"``
        (everyone's do).

        It always adds a new connection; an app's existing ones stay. Needs
        a key with the ``connections:write`` scope. A retried request never
        connects it twice.
        """
        request = _create_request(app, credentials, name, sharing)
        return _parse_one(self._client._send(request))

    def test(self, connection: ConnectionRef) -> Connection:
        """Ask the app whether it still accepts a connection. The connection
        comes back with the answer as its ``last_test``. Only reads."""
        return _parse_one(self._client._send(_test_request(connection)))

    def delete(self, connection: ConnectionRef) -> DeletedConnection:
        """Remove a connection. This can't be undone.

        A workflow listening through it is turned off, and steps that named
        it stop working rather than act as another account. Needs a key with
        the ``connections:write`` scope, made by a member allowed to change
        it (``PermissionDeniedError`` otherwise). A retried request never
        removes it twice.
        """
        response = self._client._send(_delete_request(connection))
        return _parse_deleted(response)


class AsyncConnections:
    """The workspace's connections to apps."""

    def __init__(self, client: AsyncLodol) -> None:
        self._client = client

    async def list(self, *, app: AppRef | None = None) -> list[Connection]:
        """The connections the key's member may use, newest first; ``app``
        keeps one app's. ``connection.in_use`` marks the one their runs use
        for its app. Needs a key with the ``connections:read`` scope."""
        return _parse_list(await self._client._send(_list_request(app)))

    async def get(self, connection: ConnectionRef) -> Connection:
        """A connection as it is now. One the key's member can't use (a
        teammate's own) raises ``NotFoundError``, as one that doesn't exist
        does."""
        return _parse_one(await self._client._send(_get_request(connection)))

    async def create(
        self,
        app: AppRef,
        credentials: Mapping[str, Any],
        *,
        name: str | None = None,
        sharing: str | None = None,
    ) -> Connection:
        """Connect an app that takes a key or other credentials.

        ``credentials`` gives each credential the app takes, by id, as
        ``apps.get(app).credentials`` lists them. Lodol asks the app whether
        it accepts them first, and saves nothing if it doesn't:
        ``BadRequestError`` with code ``"credentials_rejected"``. An app you
        connect by signing in can't be connected this way: it raises
        ``ConnectInBrowserError`` (a ``BadRequestError``, code
        ``"connect_in_browser"``), whose ``connect_url`` says where a person
        connects it. ``sharing`` is
        ``"personal"`` (only your own runs use it) or ``"workspace"``
        (everyone's do).

        It always adds a new connection; an app's existing ones stay. Needs
        a key with the ``connections:write`` scope. A retried request never
        connects it twice.
        """
        request = _create_request(app, credentials, name, sharing)
        return _parse_one(await self._client._send(request))

    async def test(self, connection: ConnectionRef) -> Connection:
        """Ask the app whether it still accepts a connection. The connection
        comes back with the answer as its ``last_test``. Only reads."""
        return _parse_one(await self._client._send(_test_request(connection)))

    async def delete(self, connection: ConnectionRef) -> DeletedConnection:
        """Remove a connection. This can't be undone.

        A workflow listening through it is turned off, and steps that named
        it stop working rather than act as another account. Needs a key with
        the ``connections:write`` scope, made by a member allowed to change
        it (``PermissionDeniedError`` otherwise). A retried request never
        removes it twice.
        """
        response = await self._client._send(_delete_request(connection))
        return _parse_deleted(response)


def app_id(app: AppRef) -> str:
    return object_id(app, App, "app")


def _connection_id(connection: ConnectionRef) -> str:
    return object_id(connection, Connection, "connection")


def _list_request(app: AppRef | None) -> APIRequest:
    params = None if app is None else {"app": app_id(app)}
    return APIRequest("GET", "/connections", params=params)


def _parse_list(response: APIResponse) -> list[Connection]:
    body = expect_object(response, "GET /connections")
    items = expect_list(
        body.get("connections"), "GET /connections field 'connections'", response
    )
    return [Connection.from_api(item) for item in items]


def _get_request(connection: ConnectionRef) -> APIRequest:
    return APIRequest("GET", f"/connections/{path_id(_connection_id(connection))}")


def _parse_one(response: APIResponse) -> Connection:
    return Connection.from_api(expect_object(response, "/connections/{id}"))


def _create_request(
    app: AppRef,
    credentials: Mapping[str, Any],
    name: str | None,
    sharing: str | None,
) -> APIRequest:
    if not isinstance(credentials, Mapping):
        raise TypeError(
            "credentials must be a dict of the app's credentials by id, such as "
            f'{{"secretKey": "..."}}, not {type(credentials).__name__}'
        )
    for key in credentials:
        if not isinstance(key, str):
            raise TypeError(f"Credential ids must be text, not {type(key).__name__}")
    body: dict[str, Any] = {"app": app_id(app), "credentials": dict(credentials)}
    if name is not None:
        body["name"] = text(name, "name")
    if sharing is not None:
        if sharing not in _SHARING:
            raise ValueError(
                f"sharing must be 'personal' (only your own runs use it) or "
                f"'workspace' (everyone's do), not {sharing!r}. Share it with "
                "particular roles in Lodol."
            )
        body["sharing"] = sharing
    return APIRequest(
        "POST",
        "/connections",
        body=body,
        idempotency_key=new_idempotency_key("connection-create"),
    )


def _test_request(connection: ConnectionRef) -> APIRequest:
    # It changes nothing but the record of the last test, so it can be sent
    # again whatever happened to it.
    return APIRequest(
        "POST",
        f"/connections/{path_id(_connection_id(connection))}/test",
        read_only=True,
    )


def _delete_request(connection: ConnectionRef) -> APIRequest:
    # Lodol takes an Idempotency-Key here, so a retry replays the first
    # answer rather than reporting the connection gone.
    return APIRequest(
        "DELETE",
        f"/connections/{path_id(_connection_id(connection))}",
        idempotency_key=new_idempotency_key("connection-delete"),
    )


def _parse_deleted(response: APIResponse) -> DeletedConnection:
    return DeletedConnection.from_api(
        expect_object(response, "DELETE /connections/{id}")
    )
