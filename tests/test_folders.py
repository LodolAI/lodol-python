"""Folders and the Trash."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable

import pytest

from lodol import (
    DeletedFolder,
    Folder,
    FolderItem,
    Lodol,
    TrashItem,
    Workflow,
)
from tests.conftest import FakeAPI, respond

FOLDER = {
    "folder_id": "6b10",
    "name": "Invoices",
    "path": "Invoices",
    "parent_folder_id": None,
    "url": "https://app.lodol.com/workflows?folderId=6b10",
}


def test_list(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(200, {"folders": [{**FOLDER, "workflows": 3}], "next_offset": 1}),
        respond(200, {"folders": [], "next_offset": None}),
    )

    folders = list(client.folders.list(search="inv"))

    assert api.sent(0)[2] == {"limit": "100", "offset": "0", "query": "inv"}
    assert folders == [
        Folder(
            id="6b10",
            name="Invoices",
            path="Invoices",
            url=FOLDER["url"],
            workflow_count=3,
        )
    ]


def test_get_says_whats_in_it(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            200,
            {
                "folder": {**FOLDER, "access": "edit"},
                "subfolders": [{"folder_id": "6b11", "name": "Paid"}],
                "workflows": [{"workflow_id": "665f", "name": "Monthly report"}],
                "documents": [],
                "websites": [],
            },
        )
    )

    folder = client.folders.get("6b10")

    assert folder.id == "6b10" and folder.name == "Invoices"
    assert folder.contents == [
        FolderItem(kind="folder", id="6b11", name="Paid"),
        FolderItem(kind="workflow", id="665f", name="Monthly report"),
    ]
    assert [item.id for item in folder.workflows] == ["665f"]


def test_create_rename_and_move(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(201, {**FOLDER, "folder_id": "6b11", "parent_folder_id": "6b10"}),
        respond(200, {**FOLDER, "name": "Bills"}),
        respond(
            200,
            {
                "moved": [{"type": "workflow", "id": "665f", "name": "Monthly report"}],
                "folder": None,
            },
        ),
    )

    sub = client.folders.create("Paid", parent=Folder(id="6b10", name="Invoices"))
    renamed = client.folders.rename("6b10", "Bills")
    moved = client.folders.move(
        None, workflows=[Workflow(id="665f", name="x")], folders=[sub]
    )

    assert api.body(0) == {"name": "Paid", "parent_folder_id": "6b10"}
    assert api.sent(1)[:2] == ("PATCH", "/folders/6b10")
    assert renamed.name == "Bills"
    assert api.body(2) == {
        "items": [{"type": "workflow", "id": "665f"}, {"type": "folder", "id": "6b11"}],
        "folder_id": None,
    }
    assert moved == [FolderItem(kind="workflow", id="665f", name="Monthly report")]
    assert all("Idempotency-Key" in request.headers for request in api.requests)


def test_delete_and_restore(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            200,
            {
                "folder_id": "6b10",
                "name": "Invoices",
                "deleted": True,
                "in_trash": True,
                "restorable_until": "2026-12-30T09:00:00+00:00",
            },
        ),
        respond(200, {**FOLDER, "restored": True}),
    )

    deleted = client.folders.delete("6b10")
    restored = client.folders.restore(deleted)

    assert deleted == DeletedFolder(
        id="6b10",
        name="Invoices",
        restorable_until=dt.datetime(2026, 12, 30, 9, tzinfo=dt.timezone.utc),
    )
    assert api.sent(0)[:2] == ("DELETE", "/folders/6b10")
    assert api.requests[0].headers["Idempotency-Key"].startswith("lodol-folder-delete-")
    assert api.sent(1)[:2] == ("POST", "/folders/6b10/restore")
    assert restored.id == "6b10"


def test_trash(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            200,
            {
                "items": [
                    {
                        "type": "workflow",
                        "workflow_id": "665f",
                        "name": "Monthly report",
                        "deleted_at": "2026-11-30T09:00:00+00:00",
                        "deleted_by": "Ada",
                        "deleted_for_good_at": "2026-12-30T09:00:00+00:00",
                        "goes_back_to": "Invoices",
                        "restore_with": "POST /api/v1/workflows/<workflow_id>/restore",
                    }
                ],
                "has_more": False,
            },
        ),
        respond(
            200, {"workflow_id": "665f", "name": "Monthly report", "restored": True}
        ),
    )

    (item,) = client.trash.list(kind="workflow", search="report", limit=10)
    restored = client.workflows.restore(item)

    assert api.sent(0) == (
        "GET",
        "/trash",
        {"kind": "workflow", "query": "report", "limit": "10"},
    )
    assert item.kind == "workflow" and item.id == "665f"
    assert item.restorable_until == dt.datetime(2026, 12, 30, 9, tzinfo=dt.timezone.utc)
    assert item.goes_back_to == "Invoices"
    assert api.sent(1)[:2] == ("POST", "/workflows/665f/restore")
    assert restored.id == "665f"


FOLDER_IN_TRASH = TrashItem(kind="folder", id="6b10", name="Invoices")
WORKFLOW_IN_TRASH = TrashItem(kind="workflow", id="665f", name="Monthly report")


@pytest.mark.parametrize(
    ("call", "error", "complaint"),
    [
        (lambda c: c.folders.move("6b10"), ValueError, "Nothing to move"),
        (lambda c: c.folders.move("6b10", workflows="665f"), TypeError, "list"),
        (lambda c: c.folders.create(""), ValueError, "name is empty"),
        (
            lambda c: c.folders.restore(WORKFLOW_IN_TRASH),
            ValueError,
            "workflows.restore",
        ),
        (lambda c: c.workflows.restore(FOLDER_IN_TRASH), ValueError, "folders.restore"),
        (
            lambda c: c.folders.get(FolderItem(kind="workflow", id="665f", name="x")),
            ValueError,
            "not a folder",
        ),
        (lambda c: c.trash.list(kind="document"), ValueError, "kind"),
        (lambda c: c.trash.list(limit=500), ValueError, "limit"),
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
