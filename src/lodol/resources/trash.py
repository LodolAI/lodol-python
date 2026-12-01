"""The Trash: what was deleted in the last 30 days, which can still be
restored. Needs a key with the ``workflows:delete`` scope, made by a member
allowed to delete workflows."""

from __future__ import annotations

from typing import TYPE_CHECKING

from lodol._transport import APIRequest, APIResponse, expect_list, expect_object
from lodol.models import TrashItem
from lodol.resources._common import text

if TYPE_CHECKING:  # pragma: no cover - only for type hints
    from lodol.client import AsyncLodol, Lodol

# What the Trash holds that the SDK can restore, and the most it lists.
_KINDS = ("workflow", "folder")
MAX_TRASH_LISTED = 200


class Trash:
    """What was deleted, and can be restored."""

    def __init__(self, client: Lodol) -> None:
        self._client = client

    def list(
        self,
        *,
        kind: str | None = None,
        search: str | None = None,
        limit: int = MAX_TRASH_LISTED,
    ) -> list[TrashItem]:
        """What is in the Trash, most recently deleted first: everything,
        or one ``kind`` (``"workflow"`` or ``"folder"``), or what has
        ``search`` in its name. Up to ``limit``, at most 200: Lodol lists no
        further. A folder's contents go with it, and aren't listed.
        ``workflows.restore`` and ``folders.restore`` take an item."""
        return _parse(self._client._send(_list_request(kind, search, limit)))


class AsyncTrash:
    """What was deleted, and can be restored."""

    def __init__(self, client: AsyncLodol) -> None:
        self._client = client

    async def list(
        self,
        *,
        kind: str | None = None,
        search: str | None = None,
        limit: int = MAX_TRASH_LISTED,
    ) -> list[TrashItem]:
        """What is in the Trash, most recently deleted first: everything,
        or one ``kind`` (``"workflow"`` or ``"folder"``), or what has
        ``search`` in its name. Up to ``limit``, at most 200: Lodol lists no
        further. A folder's contents go with it, and aren't listed.
        ``workflows.restore`` and ``folders.restore`` take an item."""
        return _parse(await self._client._send(_list_request(kind, search, limit)))


def _list_request(kind: str | None, search: str | None, limit: int) -> APIRequest:
    params = {}
    if kind is not None:
        if kind not in _KINDS:
            raise ValueError(f"kind must be 'workflow' or 'folder', not {kind!r}")
        params["kind"] = kind
    if search is not None:
        params["query"] = text(search, "search").strip()
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= MAX_TRASH_LISTED
    ):
        raise ValueError(f"limit must be a whole number from 1 to {MAX_TRASH_LISTED}")
    params["limit"] = str(limit)
    return APIRequest("GET", "/trash", params=params)


def _parse(response: APIResponse) -> list[TrashItem]:
    body = expect_object(response, "GET /trash")
    items = expect_list(body.get("items"), "GET /trash field 'items'", response)
    return [TrashItem.from_api(item) for item in items]
