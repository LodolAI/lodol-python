"""The Trash: what was deleted in the last 30 days, which can still be
restored. Needs a key with the ``workflows:delete`` scope, made by a member
allowed to delete workflows."""

from __future__ import annotations

from typing import TYPE_CHECKING

from lodol._transport import APIResponse
from lodol.models import TrashItem
from lodol.pagination import AsyncPaginator, Paginator, check_limit
from lodol.resources._common import list_request, parse_page, text

if TYPE_CHECKING:  # pragma: no cover - only for type hints
    from lodol.client import AsyncLodol, Lodol

# What the Trash holds. Documents and websites are restored in Lodol.
_TYPES = ("workflow", "folder", "document", "website")


class Trash:
    """What was deleted, and can be restored."""

    def __init__(self, client: Lodol) -> None:
        self._client = client

    def list(
        self,
        *,
        type: str | None = None,  # pylint: disable=redefined-builtin
        search: str | None = None,
        limit: int | None = None,
    ) -> Paginator[TrashItem]:
        """What is in the Trash, most recently deleted first: everything,
        or one ``type`` (``"workflow"``, ``"folder"``, ``"document"`` or
        ``"website"``), or what has
        ``search`` in its name. A folder's contents go with it, and aren't
        listed. ``workflows.restore`` and ``folders.restore`` take an item.
        Loop over the result; pages are fetched as you go."""
        filters = _filters(type, search)
        limit = check_limit(limit)

        def fetch_page(
            cursor: str | None, size: int
        ) -> tuple[list[TrashItem], str | None]:
            request = list_request("/trash", filters, cursor, size)
            return _parse(self._client._send(request))

        return Paginator(fetch_page, limit=limit, noun="items in the Trash")


class AsyncTrash:
    """What was deleted, and can be restored."""

    def __init__(self, client: AsyncLodol) -> None:
        self._client = client

    def list(
        self,
        *,
        type: str | None = None,  # pylint: disable=redefined-builtin
        search: str | None = None,
        limit: int | None = None,
    ) -> AsyncPaginator[TrashItem]:
        """What is in the Trash, most recently deleted first: everything,
        or one ``type`` (``"workflow"``, ``"folder"``, ``"document"`` or
        ``"website"``), or what has
        ``search`` in its name. A folder's contents go with it, and aren't
        listed. ``workflows.restore`` and ``folders.restore`` take an item.
        Loop over the result with ``async for``; pages are fetched as you
        go."""
        filters = _filters(type, search)
        limit = check_limit(limit)

        async def fetch_page(
            cursor: str | None, size: int
        ) -> tuple[list[TrashItem], str | None]:
            request = list_request("/trash", filters, cursor, size)
            return _parse(await self._client._send(request))

        return AsyncPaginator(fetch_page, limit=limit, noun="items in the Trash")


def _filters(type_: str | None, search: str | None) -> dict[str, str | list[str]]:
    filters: dict[str, str | list[str]] = {}
    if type_ is not None:
        if type_ not in _TYPES:
            raise ValueError(
                "type must be 'workflow', 'folder', 'document' or 'website', "
                f"not {type_!r}"
            )
        filters["type"] = type_
    if search is not None:
        filters["search"] = text(search, "search").strip()
    return filters


def _parse(response: APIResponse) -> tuple[list[TrashItem], str | None]:
    return parse_page(response, "GET /trash", "items", TrashItem.from_api)
