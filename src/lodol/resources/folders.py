"""Folders: how the workspace's workflows are organised.

A key reaches the folders the member who made it may see. Reading needs
the ``workflows:read`` scope, making, renaming and moving ``workflows:write``,
and deleting and restoring ``workflows:delete``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Sequence

from lodol._transport import (
    APIRequest,
    APIResponse,
    expect_list,
    expect_object,
    new_idempotency_key,
    path_id,
)
from lodol.exceptions import APIResponseValidationError
from lodol.models import Deleted, Folder, FolderItem, TrashItem
from lodol.pagination import AsyncPaginator, Paginator, check_limit
from lodol.resources._common import (
    list_request,
    object_id,
    parse_page,
    restore_with,
    text,
)
from lodol.resources.workflows import WorkflowRef, _workflow_id

if TYPE_CHECKING:  # pragma: no cover - only for type hints
    from lodol.client import AsyncLodol, Lodol

FolderRef = str | Folder | FolderItem
DeletedRef = str | Deleted | TrashItem
# What a move moved. (Named here: in the classes, ``list`` is their method.)
Moved = list[FolderItem]


class Folders:
    """The workspace's folders."""

    def __init__(self, client: Lodol) -> None:
        self._client = client

    def list(
        self, *, search: str | None = None, limit: int | None = None
    ) -> Paginator[Folder]:
        """The folders the key's member may see, by path, so each is
        followed by its subfolders (those whose name contains ``search``, if
        given), each with how many workflows it holds. Loop over the result; pages are fetched as you go.
        """
        query = None if search is None else text(search, "search").strip()
        limit = check_limit(limit)

        def fetch_page(
            cursor: str | None, size: int
        ) -> tuple[list[Folder], str | None]:
            response = self._client._send(_list_request(query, cursor, size))
            return _parse_page(response)

        return Paginator(fetch_page, limit=limit, noun="folders", order="by path")

    def get(self, folder: FolderRef) -> Folder:
        """A folder, with the folders and workflows in it."""
        response = self._client._send(APIRequest("GET", _path(folder)))
        return _parse_folder(response)

    def create(self, name: str, *, parent: FolderRef | None = None) -> Folder:
        """Make a folder, inside ``parent`` or at the top level. A retried
        request never makes two."""
        response = self._client._send(_create_request(name, parent))
        return _parse_folder(response)

    def rename(self, folder: FolderRef, name: str) -> Folder:
        """Rename a folder."""
        response = self._client._send(_rename_request(folder, name))
        return _parse_folder(response)

    def move(
        self,
        to: FolderRef | None,
        *,
        workflows: Sequence[WorkflowRef | FolderItem] = (),
        folders: Sequence[FolderRef] = (),
        documents: Sequence[str | FolderItem] = (),
        websites: Sequence[str | FolderItem] = (),
    ) -> Moved:
        """Move workflows, folders, documents and websites into the folder
        ``to``, or, with ``to=None``, out of their folders to the top level.
        Each is given by id, or as a ``FolderItem`` that ``folders.move``
        returned; workflows and folders also as ``folders.get`` lists them
        (it doesn't list documents or websites). Returns what moved. A
        retried request never moves them twice."""
        response = self._client._send(
            _move_request(to, workflows, folders, documents, websites)
        )
        return _parse_moved(response)

    def delete(self, folder: FolderRef) -> Deleted:
        """Delete a folder, with everything in it, to the Trash.
        ``folders.restore`` brings it all back for 30 days
        (``deleted.restorable_until``). A retried request never deletes
        twice."""
        response = self._client._send(_delete_request(folder))
        return Deleted.from_api(expect_object(response, "DELETE /folders/{id}"))

    def restore(self, folder: DeletedRef) -> Folder:
        """Bring a deleted folder back from the Trash, with what it held,
        where it was. Takes its id, what ``folders.delete`` returned, or its
        ``TrashItem``. One that isn't in the Trash raises
        ``NotFoundError``."""
        response = self._client._send(_restore_request(folder))
        return _parse_folder(response)


class AsyncFolders:
    """The workspace's folders."""

    def __init__(self, client: AsyncLodol) -> None:
        self._client = client

    def list(
        self, *, search: str | None = None, limit: int | None = None
    ) -> AsyncPaginator[Folder]:
        """The folders the key's member may see, by path, so each is
        followed by its subfolders (those whose name contains ``search``, if
        given), each with how many workflows it holds. Loop over the result with ``async for``; pages are fetched as you go.
        """
        query = None if search is None else text(search, "search").strip()
        limit = check_limit(limit)

        async def fetch_page(
            cursor: str | None, size: int
        ) -> tuple[list[Folder], str | None]:
            response = await self._client._send(_list_request(query, cursor, size))
            return _parse_page(response)

        return AsyncPaginator(fetch_page, limit=limit, noun="folders", order="by path")

    async def get(self, folder: FolderRef) -> Folder:
        """A folder, with the folders and workflows in it."""
        response = await self._client._send(APIRequest("GET", _path(folder)))
        return _parse_folder(response)

    async def create(self, name: str, *, parent: FolderRef | None = None) -> Folder:
        """Make a folder, inside ``parent`` or at the top level. A retried
        request never makes two."""
        response = await self._client._send(_create_request(name, parent))
        return _parse_folder(response)

    async def rename(self, folder: FolderRef, name: str) -> Folder:
        """Rename a folder."""
        response = await self._client._send(_rename_request(folder, name))
        return _parse_folder(response)

    async def move(
        self,
        to: FolderRef | None,
        *,
        workflows: Sequence[WorkflowRef | FolderItem] = (),
        folders: Sequence[FolderRef] = (),
        documents: Sequence[str | FolderItem] = (),
        websites: Sequence[str | FolderItem] = (),
    ) -> Moved:
        """Move workflows, folders, documents and websites into the folder
        ``to``, or, with ``to=None``, out of their folders to the top level.
        Each is given by id, or as a ``FolderItem`` that ``folders.move``
        returned; workflows and folders also as ``folders.get`` lists them
        (it doesn't list documents or websites). Returns what moved. A
        retried request never moves them twice."""
        response = await self._client._send(
            _move_request(to, workflows, folders, documents, websites)
        )
        return _parse_moved(response)

    async def delete(self, folder: FolderRef) -> Deleted:
        """Delete a folder, with everything in it, to the Trash.
        ``folders.restore`` brings it all back for 30 days
        (``deleted.restorable_until``). A retried request never deletes
        twice."""
        response = await self._client._send(_delete_request(folder))
        return Deleted.from_api(expect_object(response, "DELETE /folders/{id}"))

    async def restore(self, folder: DeletedRef) -> Folder:
        """Bring a deleted folder back from the Trash, with what it held,
        where it was. Takes its id, what ``folders.delete`` returned, or its
        ``TrashItem``. One that isn't in the Trash raises
        ``NotFoundError``."""
        response = await self._client._send(_restore_request(folder))
        return _parse_folder(response)


def _folder_id(folder: FolderRef) -> str:
    if isinstance(folder, FolderItem) and folder.type != "folder":
        raise ValueError(f"{folder.name!r} is a {folder.type}, not a folder")
    return object_id(folder, (Folder, FolderItem), "folder")


def _moved_workflow_id(workflow: WorkflowRef | FolderItem) -> str:
    """A workflow to move: its id, the Workflow, or the FolderItem a folder
    listed it as."""
    if isinstance(workflow, FolderItem):
        if workflow.type != "workflow":
            raise ValueError(f"{workflow.name!r} is a {workflow.type}, not a workflow")
        return object_id(workflow, FolderItem, "workflow")
    return _workflow_id(workflow)


def _moved_item_id(item: str | FolderItem, kind: str) -> str:
    """A document or website to move: its id, or the FolderItem a folder
    listed it as."""
    if isinstance(item, FolderItem):
        if item.type != kind:
            raise ValueError(f"{item.name!r} is a {item.type}, not a {kind}")
        return object_id(item, FolderItem, kind)
    if not isinstance(item, str) or not item.strip():
        raise TypeError(f"Each {kind} must be its id, as text, or a FolderItem")
    return item.strip()


def _path(folder: FolderRef, *rest: str) -> str:
    return "/".join(["/folders", path_id(_folder_id(folder)), *rest])


def _list_request(query: str | None, cursor: str | None, size: int) -> APIRequest:
    filters = {"search": query} if query else {}
    return list_request("/folders", filters, cursor, size)


def _parse_page(response: APIResponse) -> tuple[list[Folder], str | None]:
    return parse_page(response, "GET /folders", "folders", Folder.from_api)


def _parse_folder(response: APIResponse) -> Folder:
    return Folder.from_api(expect_object(response, "/folders/{id}"))


def _create_request(name: str, parent: FolderRef | None) -> APIRequest:
    body: dict[str, Any] = {"name": text(name, "name")}
    if parent is not None:
        body["parent_folder_id"] = _folder_id(parent)
    return APIRequest(
        "POST",
        "/folders",
        body=body,
        idempotency_key=new_idempotency_key("folder-create"),
    )


def _rename_request(folder: FolderRef, name: str) -> APIRequest:
    return APIRequest(
        "PATCH",
        _path(folder),
        body={"name": text(name, "name")},
        idempotency_key=new_idempotency_key("folder-rename"),
    )


def _move_request(
    to: FolderRef | None,
    workflows: Sequence[WorkflowRef | FolderItem],
    folders: Sequence[FolderRef],
    documents: Sequence[str | FolderItem] = (),
    websites: Sequence[str | FolderItem] = (),
) -> APIRequest:
    given_lists = (
        ("workflows", workflows),
        ("folders", folders),
        ("documents", documents),
        ("websites", websites),
    )
    for name, given in given_lists:
        if isinstance(given, str) or not isinstance(given, (list, tuple)):
            raise TypeError(f"{name} must be a list, not {type(given).__name__}")
    items = [{"type": "workflow", "id": _moved_workflow_id(w)} for w in workflows]
    items += [{"type": "folder", "id": _folder_id(f)} for f in folders]
    for kind, ids in (("document", documents), ("website", websites)):
        for given_item in ids:
            items.append({"type": kind, "id": _moved_item_id(given_item, kind)})
    if not items:
        raise ValueError(
            "Nothing to move: give workflows, folders, documents or websites"
        )
    return APIRequest(
        "POST",
        "/folders/move",
        body={"items": items, "folder_id": None if to is None else _folder_id(to)},
        idempotency_key=new_idempotency_key("folder-move"),
    )


def _parse_moved(response: APIResponse) -> list[FolderItem]:
    body = expect_object(response, "POST /folders/move")
    items = expect_list(body.get("moved"), "POST /folders/move field 'moved'", response)
    if not all(isinstance(item, dict) for item in items):
        raise APIResponseValidationError(
            "POST /folders/move field 'moved' held something other than objects",
            status_code=response.status_code,
            body=body,
        )
    return [FolderItem.from_api(item, str(item.get("type") or "")) for item in items]


def _delete_request(folder: FolderRef) -> APIRequest:
    # Lodol takes an Idempotency-Key here, so a retry replays the first
    # answer rather than reporting the folder gone.
    return APIRequest(
        "DELETE",
        _path(folder),
        idempotency_key=new_idempotency_key("folder-delete"),
    )


def _restore_request(folder: DeletedRef) -> APIRequest:
    if isinstance(folder, TrashItem) and folder.type != "folder":
        raise ValueError(
            f"That's a {folder.type} in the Trash, not a folder: "
            + restore_with(folder.type)
        )
    folder_id = object_id(folder, (Deleted, TrashItem, Folder), "folder")
    return APIRequest(
        "POST",
        f"/folders/{path_id(folder_id)}/restore",
        idempotency_key=new_idempotency_key("folder-restore"),
    )
