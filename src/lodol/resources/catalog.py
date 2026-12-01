"""The catalog: the apps Lodol connects to, the actions a workflow's steps
can take in them, and the triggers that can start a workflow. Any key may
look, whatever its scopes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from lodol._transport import (
    APIRequest,
    APIResponse,
    expect_list,
    expect_object,
    path_id,
)
from lodol.models import Action, App, Trigger
from lodol.pagination import AsyncPaginator, Paginator, check_limit
from lodol.resources._common import list_request, object_id, parse_page, text
from lodol.resources.connections import AppRef, app_id

if TYPE_CHECKING:  # pragma: no cover - only for type hints
    from lodol.client import AsyncLodol, Lodol

ActionRef = str | Action
TriggerRef = str | Trigger

# The most a search returns, as Lodol takes it.
MAX_SEARCH_RESULTS = 25


class Apps:
    """Apps Lodol connects to."""

    def __init__(self, client: Lodol) -> None:
        self._client = client

    def search(self, query: str, *, limit: int = 10) -> list[App]:
        """Apps that match ``query``, in plain words: an app's name (``"HubSpot"``), what it does (``"send an SMS"``) or a category (``"CRM"``). Up to ``limit``
        (at most 25), best match first."""
        response = self._client._send(_search_request("/apps", query, limit))
        return _parse_apps(response)

    def get(self, app: AppRef) -> App:
        """How an app connects, by its id (such as ``"stripe"``):
        ``app.connects`` is ``"with_credentials"``, and ``app.credentials``
        lists those ``connections.create`` takes, or ``"by_signing_in"``,
        done in Lodol at ``app.connect_url``."""
        response = self._client._send(_app_request(app))
        return App.from_api(expect_object(response, "GET /apps/{app_id}"))

    def actions(self, app: AppRef, *, limit: int | None = None) -> Paginator[Action]:
        """Every action an app offers, by its id. Loop over the
        result. ``actions.get`` has the whole of one."""
        path = f"/apps/{path_id(app_id(app))}/actions"
        limit = check_limit(limit)

        def fetch_page(
            cursor: str | None, size: int
        ) -> tuple[list[Action], str | None]:
            request = list_request(path, {}, cursor, size)
            response = self._client._send(request)
            return parse_page(
                response, "GET /apps/{app_id}/actions", "actions", Action.from_api
            )

        return Paginator(
            fetch_page, limit=limit, noun="actions", order="as Lodol lists them"
        )

    def triggers(self, app: AppRef, *, limit: int | None = None) -> Paginator[Trigger]:
        """Every trigger an app offers, by its id. Loop over the
        result. ``triggers.get`` has the whole of one."""
        path = f"/apps/{path_id(app_id(app))}/triggers"
        limit = check_limit(limit)

        def fetch_page(
            cursor: str | None, size: int
        ) -> tuple[list[Trigger], str | None]:
            request = list_request(path, {}, cursor, size)
            response = self._client._send(request)
            return parse_page(
                response, "GET /apps/{app_id}/triggers", "triggers", Trigger.from_api
            )

        return Paginator(
            fetch_page, limit=limit, noun="triggers", order="as Lodol lists them"
        )


class Actions:
    """What a workflow's steps can do in apps."""

    def __init__(self, client: Lodol) -> None:
        self._client = client

    def search(self, query: str, *, limit: int = 10) -> list[Action]:
        """Actions that match ``query``, in plain words: such as ``"send a Slack message"``. Up to ``limit``
        (at most 25), best match first."""
        response = self._client._send(_search_request("/actions", query, limit))
        return _parse_actions(response)

    def get(self, action: ActionRef) -> Action:
        """An action in full, by its id (such as ``"stripe_create_coupon"``):
        its ``path``, parameters and what it returns. An id with no action raises
        ``NotFoundError``, whose message suggests the closest."""
        response = self._client._send(
            _one_request("/actions", object_id(action, Action, "action"))
        )
        return Action.from_api(expect_object(response, "GET /actions/{id}"))


class Triggers:
    """What can start a workflow."""

    def __init__(self, client: Lodol) -> None:
        self._client = client

    def search(self, query: str, *, limit: int = 10) -> list[Trigger]:
        """Triggers that match ``query``, in plain words: such as ``"new Stripe payment"``. Up to ``limit``
        (at most 25), best match first."""
        response = self._client._send(_search_request("/triggers", query, limit))
        return _parse_triggers(response)

    def get(self, trigger: TriggerRef) -> Trigger:
        """A trigger in full, by its id (such as
        ``"stripe_new_payment_trigger"``). An id with no trigger raises
        ``NotFoundError``, whose message suggests the closest."""
        response = self._client._send(
            _one_request("/triggers", object_id(trigger, Trigger, "trigger"))
        )
        return Trigger.from_api(expect_object(response, "GET /triggers/{id}"))


class AsyncApps:
    """Apps Lodol connects to."""

    def __init__(self, client: AsyncLodol) -> None:
        self._client = client

    async def search(self, query: str, *, limit: int = 10) -> list[App]:
        """Apps that match ``query``, in plain words: an app's name (``"HubSpot"``), what it does (``"send an SMS"``) or a category (``"CRM"``). Up to ``limit``
        (at most 25), best match first."""
        response = await self._client._send(_search_request("/apps", query, limit))
        return _parse_apps(response)

    async def get(self, app: AppRef) -> App:
        """How an app connects, by its id (such as ``"stripe"``):
        ``app.connects`` is ``"with_credentials"``, and ``app.credentials``
        lists those ``connections.create`` takes, or ``"by_signing_in"``,
        done in Lodol at ``app.connect_url``."""
        response = await self._client._send(_app_request(app))
        return App.from_api(expect_object(response, "GET /apps/{app_id}"))

    def actions(
        self, app: AppRef, *, limit: int | None = None
    ) -> AsyncPaginator[Action]:
        """Every action an app offers, by its id. Loop over the
        result with ``async for``. ``actions.get`` has the whole of one."""
        path = f"/apps/{path_id(app_id(app))}/actions"
        limit = check_limit(limit)

        async def fetch_page(
            cursor: str | None, size: int
        ) -> tuple[list[Action], str | None]:
            request = list_request(path, {}, cursor, size)
            response = await self._client._send(request)
            return parse_page(
                response, "GET /apps/{app_id}/actions", "actions", Action.from_api
            )

        return AsyncPaginator(
            fetch_page, limit=limit, noun="actions", order="as Lodol lists them"
        )

    def triggers(
        self, app: AppRef, *, limit: int | None = None
    ) -> AsyncPaginator[Trigger]:
        """Every trigger an app offers, by its id. Loop over the
        result with ``async for``. ``triggers.get`` has the whole of one."""
        path = f"/apps/{path_id(app_id(app))}/triggers"
        limit = check_limit(limit)

        async def fetch_page(
            cursor: str | None, size: int
        ) -> tuple[list[Trigger], str | None]:
            request = list_request(path, {}, cursor, size)
            response = await self._client._send(request)
            return parse_page(
                response, "GET /apps/{app_id}/triggers", "triggers", Trigger.from_api
            )

        return AsyncPaginator(
            fetch_page, limit=limit, noun="triggers", order="as Lodol lists them"
        )


class AsyncActions:
    """What a workflow's steps can do in apps."""

    def __init__(self, client: AsyncLodol) -> None:
        self._client = client

    async def search(self, query: str, *, limit: int = 10) -> list[Action]:
        """Actions that match ``query``, in plain words: such as ``"send a Slack message"``. Up to ``limit``
        (at most 25), best match first."""
        response = await self._client._send(_search_request("/actions", query, limit))
        return _parse_actions(response)

    async def get(self, action: ActionRef) -> Action:
        """An action in full, by its id (such as ``"stripe_create_coupon"``):
        its ``path``, parameters and what it returns. An id with no action raises
        ``NotFoundError``, whose message suggests the closest."""
        response = await self._client._send(
            _one_request("/actions", object_id(action, Action, "action"))
        )
        return Action.from_api(expect_object(response, "GET /actions/{id}"))


class AsyncTriggers:
    """What can start a workflow."""

    def __init__(self, client: AsyncLodol) -> None:
        self._client = client

    async def search(self, query: str, *, limit: int = 10) -> list[Trigger]:
        """Triggers that match ``query``, in plain words: such as ``"new Stripe payment"``. Up to ``limit``
        (at most 25), best match first."""
        response = await self._client._send(_search_request("/triggers", query, limit))
        return _parse_triggers(response)

    async def get(self, trigger: TriggerRef) -> Trigger:
        """A trigger in full, by its id (such as
        ``"stripe_new_payment_trigger"``). An id with no trigger raises
        ``NotFoundError``, whose message suggests the closest."""
        response = await self._client._send(
            _one_request("/triggers", object_id(trigger, Trigger, "trigger"))
        )
        return Trigger.from_api(expect_object(response, "GET /triggers/{id}"))


def _search_request(path: str, query: str, limit: int) -> APIRequest:
    text(query, "query")
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= MAX_SEARCH_RESULTS
    ):
        raise ValueError(f"limit must be a whole number from 1 to {MAX_SEARCH_RESULTS}")
    return APIRequest(
        "GET", path, params={"search": query.strip(), "limit": str(limit)}
    )


def _one_request(path: str, ident: str) -> APIRequest:
    return APIRequest("GET", f"{path}/{path_id(ident)}")


def _app_request(app: AppRef) -> APIRequest:
    return _one_request("/apps", app_id(app))


def _items(response: APIResponse, context: str, key: str) -> list[dict[str, object]]:
    body = expect_object(response, context)
    return expect_list(body.get(key), f"{context} field '{key}'", response)


def _parse_apps(response: APIResponse) -> list[App]:
    return [App.from_api(item) for item in _items(response, "GET /apps", "apps")]


def _parse_actions(response: APIResponse) -> list[Action]:
    items = _items(response, "GET /actions", "actions")
    return [Action.from_api(item) for item in items]


def _parse_triggers(response: APIResponse) -> list[Trigger]:
    items = _items(response, "GET /triggers", "triggers")
    return [Trigger.from_api(item) for item in items]
