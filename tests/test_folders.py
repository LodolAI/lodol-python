"""Folders and the Trash."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable

import pytest

from lodol import Deleted, Folder, FolderItem, Lodol, Person, TrashItem, Workflow
from tests.conftest import FakeAPI, respond

FOLDER: dict[str, object] = {
    "id": "6b10",
    "name": "Invoices",
    "path": "Invoices",
    "parent_folder_id": None,
    "url": "https://app.lodol.com/workflows?folderId=6b10",
    "workflow_count": 1,
    "folder_count": 1,
}
UNTIL = "2026-12-30T09:00:00+00:00"


def test_list(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(200, {"folders": [FOLDER], "next_cursor": "1"}),
        respond(200, {"folders": [], "next_cursor": None}),
    )

    folders = list(client.folders.list(search="inv"))

    assert api.sent(0)[2] == {"search": "inv", "limit": "100"}
    assert api.sent(1)[2] == {"search": "inv", "limit": "100", "cursor": "1"}
    assert folders == [
        Folder(
            id="6b10",
            name="Invoices",
            path="Invoices",
            url="https://app.lodol.com/workflows?folderId=6b10",
            workflow_count=1,
            folder_count=1,
        )
    ]
    assert folders[0].workflows is None and "by path" in repr(client.folders.list())


def test_get_says_whats_in_it(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(
            200,
            {
                **FOLDER,
                "folders": [{"id": "6b11", "name": "Paid"}],
                "workflows": [{"id": "665f", "name": "Monthly report", "url": "u"}],
            },
        )
    )

    folder = client.folders.get("6b10")

    assert api.sent()[:2] == ("GET", "/folders/6b10")
    assert folder.folders == [FolderItem(type="folder", id="6b11", name="Paid")]
    assert folder.workflows == [
        FolderItem(type="workflow", id="665f", name="Monthly report", url="u")
    ]


def test_create_rename_and_move(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(201, {**FOLDER, "id": "6b11", "parent_folder_id": "6b10"}),
        respond(200, {**FOLDER, "name": "Bills"}),
        respond(
            200,
            {
                "moved": [{"type": "workflow", "id": "665f", "name": "Monthly report"}],
                "folder_id": None,
            },
        ),
    )

    sub = client.folders.create("Paid", parent=Folder(id="6b10", name="Invoices"))
    renamed = client.folders.rename("6b10", "Bills")
    moved = client.folders.move(
        None, workflows=[Workflow(id="665f", name="x")], folders=[sub]
    )

    assert api.body(0) == {"name": "Paid", "parent_folder_id": "6b10"}
    assert sub.parent_folder_id == "6b10"
    assert api.sent(1)[:2] == ("PATCH", "/folders/6b10")
    assert renamed.name == "Bills"
    assert api.body(2) == {
        "items": [{"type": "workflow", "id": "665f"}, {"type": "folder", "id": "6b11"}],
        "folder_id": None,
    }
    assert moved == [FolderItem(type="workflow", id="665f", name="Monthly report")]
    assert all("Idempotency-Key" in request.headers for request in api.requests)


def test_move_documents_and_websites(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(200, {"moved": [], "folder_id": "6b10"}))

    client.folders.move("6b10", documents=["d1"], websites=[" w1 "])

    assert api.body(0) == {
        "items": [{"type": "document", "id": "d1"}, {"type": "website", "id": "w1"}],
        "folder_id": "6b10",
    }


def test_move_documents_and_websites_as_a_folder_lists_them(
    client: Lodol, api: FakeAPI
) -> None:
    api.queue(respond(200, {"moved": [], "folder_id": "6b10"}))
    document = FolderItem(type="document", id="d1", name="Notes")
    website = FolderItem(type="website", id="w1", name="Shop")

    client.folders.move(None, documents=[document], websites=[website])

    assert api.body(0)["items"] == [
        {"type": "document", "id": "d1"},
        {"type": "website", "id": "w1"},
    ]
    with pytest.raises(ValueError, match="is a website, not a document"):
        client.folders.move(None, documents=[website])


def test_a_website_in_the_trash_is_restored_in_lodol(
    client: Lodol, api: FakeAPI
) -> None:
    api.queue(
        respond(200, {"items": [{"type": "website", "id": "a1"}], "next_cursor": None})
    )

    (website,) = client.trash.list(type="website")

    assert api.sent()[2] == {"type": "website", "limit": "100"}
    with pytest.raises(ValueError, match="restore it in Lodol"):
        client.folders.restore(website)
    with pytest.raises(ValueError, match="restore it in Lodol"):
        client.workflows.restore(website)


def test_delete_and_restore(client: Lodol, api: FakeAPI) -> None:
    api.queue(
        respond(200, {"id": "6b10", "deleted": True, "restorable_until": UNTIL}),
        respond(200, FOLDER),
    )

    deleted = client.folders.delete("6b10")
    restored = client.folders.restore(deleted)

    assert deleted == Deleted(
        id="6b10",
        restorable_until=dt.datetime(2026, 12, 30, 9, tzinfo=dt.timezone.utc),
    )
    assert api.sent(0)[:2] == ("DELETE", "/folders/6b10")
    assert api.requests[0].headers["Idempotency-Key"].startswith("lodol-folder-delete-")
    assert api.sent(1)[:2] == ("POST", "/folders/6b10/restore")
    assert restored.id == "6b10"


def test_trash(client: Lodol, api: FakeAPI) -> None:
    item = {
        "type": "workflow",
        "id": "665f",
        "name": "Monthly report",
        "deleted_at": "2026-11-30T09:00:00+00:00",
        "deleted_by": {"id": "u1", "name": "Ada"},
        "restorable_until": UNTIL,
        "restores_to": "Invoices",
    }
    api.queue(
        respond(200, {"items": [item], "next_cursor": "1"}),
        respond(200, {"items": [], "next_cursor": None}),
        respond(200, {"id": "665f", "name": "Monthly report"}),
    )

    (trashed,) = client.trash.list(type="workflow", search="report")
    restored = client.workflows.restore(trashed)

    assert api.sent(0) == (
        "GET",
        "/trash",
        {"type": "workflow", "search": "report", "limit": "100"},
    )
    assert api.sent(1)[2]["cursor"] == "1"
    assert trashed == TrashItem(
        type="workflow",
        id="665f",
        name="Monthly report",
        deleted_at=dt.datetime(2026, 11, 30, 9, tzinfo=dt.timezone.utc),
        deleted_by=Person(id="u1", name="Ada"),
        restorable_until=dt.datetime(2026, 12, 30, 9, tzinfo=dt.timezone.utc),
        restores_to="Invoices",
    )
    assert api.sent(2)[:2] == ("POST", "/workflows/665f/restore")
    assert restored == Workflow(id="665f", name="Monthly report")


FOLDER_IN_TRASH = TrashItem(type="folder", id="6b10", name="Invoices")
WORKFLOW_IN_TRASH = TrashItem(type="workflow", id="665f", name="Monthly report")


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
            lambda c: c.folders.get(FolderItem(type="workflow", id="665f", name="x")),
            ValueError,
            "not a folder",
        ),
        (lambda c: c.trash.list(type="run"), ValueError, "type"),
        (lambda c: c.trash.list(limit=0), ValueError, "limit"),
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


def test_move_takes_the_workflows_a_folder_lists(client: Lodol, api: FakeAPI) -> None:
    api.queue(respond(200, {"moved": [], "folder_id": "6b10"}))
    workflow = FolderItem.from_api({"id": "665f", "name": "Report"}, "workflow")
    folder = FolderItem.from_api({"id": "6b11", "name": "Paid"}, "folder")

    client.folders.move("6b10", workflows=[workflow])

    assert api.body(0)["items"] == [{"type": "workflow", "id": "665f"}]
    with pytest.raises(ValueError, match="'Paid' is a folder, not a workflow"):
        client.folders.move("6b10", workflows=[folder])
