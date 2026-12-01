"""Workflows: list them, look one up, create or change one, run one, turn one
on or off, copy one, go back to an earlier version, delete one and restore it."""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Any, Mapping, Sequence

from lodol._transport import (
    APIRequest,
    APIResponse,
    encode_json,
    expect_list,
    expect_object,
    idempotency_key_for,
    new_idempotency_key,
    path_id,
)
from lodol.models import (
    DeletedWorkflow,
    NextRuns,
    RestoredWorkflow,
    Run,
    TrashItem,
    Workflow,
    WorkflowCheck,
    WorkflowCopy,
    WorkflowSettings,
    WorkflowSwitch,
    WorkflowVersion,
)
from lodol.pagination import AsyncPaginator, Paginator, check_limit
from lodol.resources._common import object_id, offset_cursor, text
from lodol.resources.runs import check_wait_options, warn_listening

if TYPE_CHECKING:  # pragma: no cover - only for type hints
    from lodol.client import AsyncLodol, Lodol

WorkflowRef = str | Workflow | WorkflowCopy | RestoredWorkflow | WorkflowSwitch
# What stands for a workflow, beside its id.
_WORKFLOW_MODELS = (Workflow, WorkflowCopy, RestoredWorkflow, WorkflowSwitch)
DeletedWorkflowRef = str | DeletedWorkflow | TrashItem
VersionRef = str | WorkflowVersion


class Workflows:
    """The workspace's workflows."""

    def __init__(self, client: Lodol) -> None:
        self._client = client

    def list(self) -> list[Workflow]:
        """Every workflow in the workspace."""
        return _parse_list(self._client._send(APIRequest("GET", "/workflows")))

    def get(self, workflow: WorkflowRef) -> Workflow:
        """A workflow as it is now, including its steps (``program``).

        Takes the workflow's ``id``, or the id of any version of it.
        """
        response = self._client._send(_get_request(workflow))
        return Workflow.from_api(expect_object(response, "GET /workflows/{id}"))

    def validate(self, program: Mapping[str, Any]) -> WorkflowCheck:
        """Check a program without saving it: whether it is valid in the
        workspace, and if not, what to fix (``check.error``).

        ``program`` is a workflow's steps, as Lodol stores them
        (``Workflow.program``). For a valid one, ``check.warnings`` names
        likely mistakes, and ``check.raw["preview"]`` has a dry run of it
        against mocked apps. Nothing is saved or run. Needs a key with the
        ``workflows:write`` scope.

        It doesn't check what the key's member may use (connections, and the
        workflows it calls), as saving does, so a program that passes can
        still be refused by ``create``, ``update`` or ``edit``.
        """
        response = self._client._send(_validate_request(program))
        return _parse_check(response)

    def create(
        self, name: str, program: Mapping[str, Any], *, description: str = ""
    ) -> Workflow:
        """Save a new workflow, published, and private to the key's member
        until they share it in Lodol. Creating it doesn't run it.

        ``program`` is its steps, as Lodol stores them (``Workflow.program``);
        ``workflows.validate`` checks one first. A program Lodol can't save
        is refused with ``BadRequestError`` (code ``"invalid_workflow"``)
        saying what to fix, and nothing is saved. The workflow comes back as
        ``workflows.get`` gives it, with where to open it (``url``) and the
        apps it uses that the key's member has yet to connect
        (``apps_to_connect``), which it can't run without.

        Needs a key with the ``workflows:write`` scope, made by a member
        allowed to create workflows. A retried request never saves it twice.
        """
        response = self._client._send(_create_request(name, program, description))
        return _parse_saved(response, "POST /workflows")

    def update(
        self,
        workflow: WorkflowRef,
        *,
        program: Mapping[str, Any] | None = None,
        name: str | None = None,
        description: str | None = None,
    ) -> Workflow:
        """Replace a workflow's steps (``program``), its name or its
        description. What's left out stays as it is. It is saved as an edit
        in Lodol is: as a new version, or, when the workflow was saved within
        the last few minutes, over that version, whose ``version_id`` then
        stays the same.

        A program Lodol can't save, or one with no steps for a workflow that
        has some, is refused with ``BadRequestError`` (code
        ``"invalid_workflow"``), and nothing changes. A workflow that's on
        stays on, listening with the new version, when the member who made
        the key turned it on, or when only its name or description changes.
        A save that turns it off, such as another member's change to its
        steps, sets ``trigger_paused``: run it again to set it listening on
        the new version.

        Needs a key with the ``workflows:write`` scope, made by a member
        allowed to edit it. A retried request never saves it twice.
        """
        request = _update_request(workflow, program, name, description)
        return _parse_saved(self._client._send(request), "PUT /workflows/{id}")

    def edit(
        self,
        workflow: WorkflowRef,
        operations: Sequence[Mapping[str, Any]],
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> Workflow:
        """Change a workflow's steps with JSON Patch ``operations``, applied
        in order to its program as it is now, with a new ``name`` or
        ``description`` if given.

        Each operation is a dict such as ``{"op": "replace", "path":
        "/body/0/...", "value": ...}``, with ``"op"`` ``"replace"``,
        ``"add"`` or ``"remove"``. Operations that can't be applied are
        refused with ``BadRequestError``, as is a result Lodol can't save
        (code ``"invalid_workflow"``), and nothing changes. Otherwise it is
        saved as ``update`` saves.
        """
        request = _edit_request(workflow, operations, name, description)
        return _parse_saved(self._client._send(request), "PATCH /workflows/{id}")

    def run(
        self,
        workflow: WorkflowRef,
        *,
        inputs: Mapping[str, Any] | None = None,
        wait: bool = False,
        timeout: float | None = None,
        idempotency_key: str | None = None,
    ) -> Run:
        """Start a run of a workflow, as it is now.

        ``inputs`` gives values for the inputs the workflow declares, by name
        (``workflow.inputs`` lists them). A value Lodol can't use for its
        input refuses the run with ``BadRequestError`` naming the input, and
        nothing runs.

        By default this returns as soon as the run is queued. A run started
        while the workspace already has as many going as its plan allows
        stays ``queued`` until one of them finishes. ``wait=True`` returns
        once it has succeeded, with its step results, and raises
        ``RunFailedError`` if it fails or is stopped; ``timeout`` then bounds
        the wait in seconds (see ``runs.wait``).

        A workflow that starts from its own trigger or schedule
        (``workflow.starts_from_trigger``) doesn't run to an end: running it
        sets it listening, and each event it catches starts a run of its own. With ``wait=True`` it returns at once, with
        a warning, since there is no end to wait for.

        A retried request never starts a second run. To make sure a run
        happens once across separate calls, such as a job that may run
        again after a crash, pass the same ``idempotency_key`` each time,
        e.g. ``f"monthly-report:{client_id}:{month}"``. Lodol remembers a key
        for 24 hours.
        """
        request = _run_request(workflow, inputs, wait, timeout, idempotency_key)
        started = Run.from_api(
            expect_object(self._client._send(request), "POST /workflows/{id}/run-async")
        )
        if not wait or _listening(started, workflow):
            return started
        return self._client.runs.wait(started, timeout=timeout)

    def delete(self, workflow: WorkflowRef) -> DeletedWorkflow:
        """Delete a workflow and every version of it, to the Trash.

        Runs in progress are stopped and its trigger or schedule stops
        listening, as when it is deleted in the app; its past runs stay
        readable. ``workflows.restore`` brings it back, with the same
        ``id``, for 30 days (``deleted.restorable_until``). Needs a key with
        the ``workflows:delete`` scope, made by a member allowed to delete
        workflows. Never retried: if the request times out, check with
        ``workflows.get`` before trying again.
        """
        response = self._client._send(_delete_request(workflow))
        return DeletedWorkflow.from_api(
            expect_object(response, "DELETE /workflows/{id}")
        )

    def turn_on(self, workflow: WorkflowRef) -> WorkflowSwitch:
        """Turn on a workflow that starts from its own trigger or schedule,
        without running it: from now on, each event it catches, or each time
        its schedule comes round, starts a run of its own.

        A workflow that's already on stays on. One that runs only when
        started has no on or off: ``BadRequestError`` with code
        ``"workflow_not_runnable"``. One that can't listen yet (an app it
        uses isn't connected, or a setting is blank) is refused with
        ``BadRequestError`` saying what it needs. Needs a key with the
        ``workflows:execute`` scope. A retried request never turns it on
        twice.
        """
        response = self._client._send(_turn_on_request(workflow))
        return WorkflowSwitch.from_api(
            expect_object(response, "POST /workflows/{id}/turn-on")
        )

    def turn_off(self, workflow: WorkflowRef) -> WorkflowSwitch:
        """Turn off a workflow that starts from its own trigger or schedule:
        it stops listening, and nothing starts it until it is turned on (or
        run) again. A run it already started finishes.

        ``was_on`` says whether it was on. One that runs only when started
        is refused with ``BadRequestError`` (code
        ``"workflow_not_runnable"``). Needs a key with the
        ``workflows:execute`` scope, made by a member allowed to run
        workflows. A retried request never turns it off twice.
        """
        response = self._client._send(_turn_off_request(workflow))
        return WorkflowSwitch.from_api(
            expect_object(response, "POST /workflows/{id}/turn-off")
        )

    def duplicate(
        self, workflow: WorkflowRef, *, name: str | None = None
    ) -> WorkflowCopy:
        """Copy a workflow, as a new workflow in the same folder, named
        ``name`` or the original's with "(copy)". A copy of one that starts
        itself is off until it is turned on.

        Needs a key with the ``workflows:write`` scope. A retried request
        never makes two copies.
        """
        response = self._client._send(_duplicate_request(workflow, name))
        return WorkflowCopy.from_api(
            expect_object(response, "POST /workflows/{id}/duplicate")
        )

    def restore(self, workflow: DeletedWorkflowRef) -> RestoredWorkflow:
        """Bring a deleted workflow back from the Trash, with every version
        and the ``id`` it had, within 30 days of deleting it.

        Takes its id, what ``workflows.delete`` returned, or its
        ``TrashItem``. One that isn't in the Trash (never deleted, already
        restored, or deleted for good) raises ``NotFoundError``. Needs a key
        with the ``workflows:delete`` scope. A retried request never
        restores it twice.
        """
        response = self._client._send(_restore_request(workflow))
        return RestoredWorkflow.from_api(
            expect_object(response, "POST /workflows/{id}/restore")
        )

    def restore_version(
        self, workflow: WorkflowRef, version: VersionRef
    ) -> WorkflowVersion:
        """Make an earlier version of a workflow the current one. It is saved
        as a new version, so the one it replaces stays in the history.

        Returns the new version. The version it is at now is refused with
        ``BadRequestError``, and a version it doesn't have raises
        ``NotFoundError``. A workflow that was on stays on, running the
        restored version, when it can. Needs a key with the
        ``workflows:write`` scope. A retried request never restores twice.
        """
        response = self._client._send(_restore_version_request(workflow, version))
        return _parse_restored_version(response)

    def next_runs(self, workflow: WorkflowRef, *, count: int | None = None) -> NextRuns:
        """When a workflow that runs on a schedule runs next: its next
        ``count`` times for each schedule it has, soonest first. One that
        doesn't run on a schedule is refused with ``BadRequestError``.
        """
        response = self._client._send(_next_runs_request(workflow, count))
        return NextRuns.from_api(
            expect_object(response, "GET /workflows/{id}/next-runs")
        )

    def settings(self, workflow: WorkflowRef) -> WorkflowSettings:
        """Who hears when a workflow fails, and after how many failed runs
        in a row it turns itself off."""
        response = self._client._send(_settings_request(workflow))
        return _parse_settings(response)

    def update_settings(
        self,
        workflow: WorkflowRef,
        *,
        tell_person_it_runs_as: bool | None = None,
        also_tell: Sequence[str] | None = None,
        turn_off_after_failures: int | None = None,
    ) -> WorkflowSettings:
        """Change who hears when a workflow fails, or when it turns itself
        off. What's left out stays as it is.

        - ``tell_person_it_runs_as``: whether the person a failing run ran as
          is told.
        - ``also_tell``: the email addresses of the other members to tell,
          replacing the whole list (``[]`` for nobody else). An address that
          isn't a member's is refused with ``BadRequestError``.
        - ``turn_off_after_failures``: turn it off once its trigger or
          schedule has started this many runs in a row that fail; 0 for
          never.

        Needs a key with the ``workflows:write`` scope. A retried request
        never changes them twice.
        """
        request = _update_settings_request(
            workflow, tell_person_it_runs_as, also_tell, turn_off_after_failures
        )
        return _parse_settings(self._client._send(request))

    def versions(
        self,
        workflow: WorkflowRef,
        *,
        named_only: bool = False,
        limit: int | None = None,
    ) -> Paginator[WorkflowVersion]:
        """A workflow's saved versions, newest first. ``named_only`` keeps
        those a person gave a name. Loop over the result; pages are
        fetched as you go, and ``limit`` stops after that many.
        """
        workflow_id = _workflow_id(workflow)
        limit = check_limit(limit)

        def fetch_page(
            cursor: str | None, size: int
        ) -> tuple[list[WorkflowVersion], str | None]:
            request = _versions_request(workflow_id, named_only, cursor, size)
            return _parse_versions(self._client._send(request))

        return Paginator(fetch_page, limit=limit, noun="versions")


class AsyncWorkflows:
    """The workspace's workflows."""

    def __init__(self, client: AsyncLodol) -> None:
        self._client = client

    async def list(self) -> list[Workflow]:
        """Every workflow in the workspace."""
        return _parse_list(await self._client._send(APIRequest("GET", "/workflows")))

    async def get(self, workflow: WorkflowRef) -> Workflow:
        """A workflow as it is now, including its steps (``program``).

        Takes the workflow's ``id``, or the id of any version of it.
        """
        response = await self._client._send(_get_request(workflow))
        return Workflow.from_api(expect_object(response, "GET /workflows/{id}"))

    async def validate(self, program: Mapping[str, Any]) -> WorkflowCheck:
        """Check a program without saving it: whether it is valid in the
        workspace, and if not, what to fix (``check.error``).

        ``program`` is a workflow's steps, as Lodol stores them
        (``Workflow.program``). For a valid one, ``check.warnings`` names
        likely mistakes, and ``check.raw["preview"]`` has a dry run of it
        against mocked apps. Nothing is saved or run. Needs a key with the
        ``workflows:write`` scope.

        It doesn't check what the key's member may use (connections, and the
        workflows it calls), as saving does, so a program that passes can
        still be refused by ``create``, ``update`` or ``edit``.
        """
        response = await self._client._send(_validate_request(program))
        return _parse_check(response)

    async def create(
        self, name: str, program: Mapping[str, Any], *, description: str = ""
    ) -> Workflow:
        """Save a new workflow, published, and private to the key's member
        until they share it in Lodol. Creating it doesn't run it.

        ``program`` is its steps, as Lodol stores them (``Workflow.program``);
        ``workflows.validate`` checks one first. A program Lodol can't save
        is refused with ``BadRequestError`` (code ``"invalid_workflow"``)
        saying what to fix, and nothing is saved. The workflow comes back as
        ``workflows.get`` gives it, with where to open it (``url``) and the
        apps it uses that the key's member has yet to connect
        (``apps_to_connect``), which it can't run without.

        Needs a key with the ``workflows:write`` scope, made by a member
        allowed to create workflows. A retried request never saves it twice.
        """
        request = _create_request(name, program, description)
        return _parse_saved(await self._client._send(request), "POST /workflows")

    async def update(
        self,
        workflow: WorkflowRef,
        *,
        program: Mapping[str, Any] | None = None,
        name: str | None = None,
        description: str | None = None,
    ) -> Workflow:
        """Replace a workflow's steps (``program``), its name or its
        description. What's left out stays as it is. It is saved as an edit
        in Lodol is: as a new version, or, when the workflow was saved within
        the last few minutes, over that version, whose ``version_id`` then
        stays the same.

        A program Lodol can't save, or one with no steps for a workflow that
        has some, is refused with ``BadRequestError`` (code
        ``"invalid_workflow"``), and nothing changes. A workflow that's on
        stays on, listening with the new version, when the member who made
        the key turned it on, or when only its name or description changes.
        A save that turns it off, such as another member's change to its
        steps, sets ``trigger_paused``: run it again to set it listening on
        the new version.

        Needs a key with the ``workflows:write`` scope, made by a member
        allowed to edit it. A retried request never saves it twice.
        """
        request = _update_request(workflow, program, name, description)
        return _parse_saved(await self._client._send(request), "PUT /workflows/{id}")

    async def edit(
        self,
        workflow: WorkflowRef,
        operations: Sequence[Mapping[str, Any]],
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> Workflow:
        """Change a workflow's steps with JSON Patch ``operations``, applied
        in order to its program as it is now, with a new ``name`` or
        ``description`` if given.

        Each operation is a dict such as ``{"op": "replace", "path":
        "/body/0/...", "value": ...}``, with ``"op"`` ``"replace"``,
        ``"add"`` or ``"remove"``. Operations that can't be applied are
        refused with ``BadRequestError``, as is a result Lodol can't save
        (code ``"invalid_workflow"``), and nothing changes. Otherwise it is
        saved as ``update`` saves.
        """
        request = _edit_request(workflow, operations, name, description)
        return _parse_saved(await self._client._send(request), "PATCH /workflows/{id}")

    async def run(
        self,
        workflow: WorkflowRef,
        *,
        inputs: Mapping[str, Any] | None = None,
        wait: bool = False,
        timeout: float | None = None,
        idempotency_key: str | None = None,
    ) -> Run:
        """Start a run of a workflow, as it is now.

        ``inputs`` gives values for the inputs the workflow declares, by name
        (``workflow.inputs`` lists them). A value Lodol can't use for its
        input refuses the run with ``BadRequestError`` naming the input, and
        nothing runs.

        By default this returns as soon as the run is queued. A run started
        while the workspace already has as many going as its plan allows
        stays ``queued`` until one of them finishes. ``wait=True`` returns
        once it has succeeded, with its step results, and raises
        ``RunFailedError`` if it fails or is stopped; ``timeout`` then bounds
        the wait in seconds (see ``runs.wait``).

        A workflow that starts from its own trigger or schedule
        (``workflow.starts_from_trigger``) doesn't run to an end: running it
        sets it listening, and each event it catches starts a run of its own. With ``wait=True`` it returns at once, with
        a warning, since there is no end to wait for.

        A retried request never starts a second run. To make sure a run
        happens once across separate calls, such as a job that may run
        again after a crash, pass the same ``idempotency_key`` each time,
        e.g. ``f"monthly-report:{client_id}:{month}"``. Lodol remembers a key
        for 24 hours.
        """
        request = _run_request(workflow, inputs, wait, timeout, idempotency_key)
        started = Run.from_api(
            expect_object(
                await self._client._send(request), "POST /workflows/{id}/run-async"
            )
        )
        if not wait or _listening(started, workflow):
            return started
        return await self._client.runs.wait(started, timeout=timeout)

    async def delete(self, workflow: WorkflowRef) -> DeletedWorkflow:
        """Delete a workflow and every version of it, to the Trash.

        Runs in progress are stopped and its trigger or schedule stops
        listening, as when it is deleted in the app; its past runs stay
        readable. ``workflows.restore`` brings it back, with the same
        ``id``, for 30 days (``deleted.restorable_until``). Needs a key with
        the ``workflows:delete`` scope, made by a member allowed to delete
        workflows. Never retried: if the request times out, check with
        ``workflows.get`` before trying again.
        """
        response = await self._client._send(_delete_request(workflow))
        return DeletedWorkflow.from_api(
            expect_object(response, "DELETE /workflows/{id}")
        )

    async def turn_on(self, workflow: WorkflowRef) -> WorkflowSwitch:
        """Turn on a workflow that starts from its own trigger or schedule,
        without running it: from now on, each event it catches, or each time
        its schedule comes round, starts a run of its own.

        A workflow that's already on stays on. One that runs only when
        started has no on or off: ``BadRequestError`` with code
        ``"workflow_not_runnable"``. One that can't listen yet (an app it
        uses isn't connected, or a setting is blank) is refused with
        ``BadRequestError`` saying what it needs. Needs a key with the
        ``workflows:execute`` scope. A retried request never turns it on
        twice.
        """
        response = await self._client._send(_turn_on_request(workflow))
        return WorkflowSwitch.from_api(
            expect_object(response, "POST /workflows/{id}/turn-on")
        )

    async def turn_off(self, workflow: WorkflowRef) -> WorkflowSwitch:
        """Turn off a workflow that starts from its own trigger or schedule:
        it stops listening, and nothing starts it until it is turned on (or
        run) again. A run it already started finishes.

        ``was_on`` says whether it was on. One that runs only when started
        is refused with ``BadRequestError`` (code
        ``"workflow_not_runnable"``). Needs a key with the
        ``workflows:execute`` scope, made by a member allowed to run
        workflows. A retried request never turns it off twice.
        """
        response = await self._client._send(_turn_off_request(workflow))
        return WorkflowSwitch.from_api(
            expect_object(response, "POST /workflows/{id}/turn-off")
        )

    async def duplicate(
        self, workflow: WorkflowRef, *, name: str | None = None
    ) -> WorkflowCopy:
        """Copy a workflow, as a new workflow in the same folder, named
        ``name`` or the original's with "(copy)". A copy of one that starts
        itself is off until it is turned on.

        Needs a key with the ``workflows:write`` scope. A retried request
        never makes two copies.
        """
        response = await self._client._send(_duplicate_request(workflow, name))
        return WorkflowCopy.from_api(
            expect_object(response, "POST /workflows/{id}/duplicate")
        )

    async def restore(self, workflow: DeletedWorkflowRef) -> RestoredWorkflow:
        """Bring a deleted workflow back from the Trash, with every version
        and the ``id`` it had, within 30 days of deleting it.

        Takes its id, what ``workflows.delete`` returned, or its
        ``TrashItem``. One that isn't in the Trash (never deleted, already
        restored, or deleted for good) raises ``NotFoundError``. Needs a key
        with the ``workflows:delete`` scope. A retried request never
        restores it twice.
        """
        response = await self._client._send(_restore_request(workflow))
        return RestoredWorkflow.from_api(
            expect_object(response, "POST /workflows/{id}/restore")
        )

    async def restore_version(
        self, workflow: WorkflowRef, version: VersionRef
    ) -> WorkflowVersion:
        """Make an earlier version of a workflow the current one. It is saved
        as a new version, so the one it replaces stays in the history.

        Returns the new version. The version it is at now is refused with
        ``BadRequestError``, and a version it doesn't have raises
        ``NotFoundError``. A workflow that was on stays on, running the
        restored version, when it can. Needs a key with the
        ``workflows:write`` scope. A retried request never restores twice.
        """
        response = await self._client._send(_restore_version_request(workflow, version))
        return _parse_restored_version(response)

    async def next_runs(
        self, workflow: WorkflowRef, *, count: int | None = None
    ) -> NextRuns:
        """When a workflow that runs on a schedule runs next: its next
        ``count`` times for each schedule it has, soonest first. One that
        doesn't run on a schedule is refused with ``BadRequestError``.
        """
        response = await self._client._send(_next_runs_request(workflow, count))
        return NextRuns.from_api(
            expect_object(response, "GET /workflows/{id}/next-runs")
        )

    async def settings(self, workflow: WorkflowRef) -> WorkflowSettings:
        """Who hears when a workflow fails, and after how many failed runs
        in a row it turns itself off."""
        response = await self._client._send(_settings_request(workflow))
        return _parse_settings(response)

    async def update_settings(
        self,
        workflow: WorkflowRef,
        *,
        tell_person_it_runs_as: bool | None = None,
        also_tell: Sequence[str] | None = None,
        turn_off_after_failures: int | None = None,
    ) -> WorkflowSettings:
        """Change who hears when a workflow fails, or when it turns itself
        off. What's left out stays as it is.

        - ``tell_person_it_runs_as``: whether the person a failing run ran as
          is told.
        - ``also_tell``: the email addresses of the other members to tell,
          replacing the whole list (``[]`` for nobody else). An address that
          isn't a member's is refused with ``BadRequestError``.
        - ``turn_off_after_failures``: turn it off once its trigger or
          schedule has started this many runs in a row that fail; 0 for
          never.

        Needs a key with the ``workflows:write`` scope. A retried request
        never changes them twice.
        """
        request = _update_settings_request(
            workflow, tell_person_it_runs_as, also_tell, turn_off_after_failures
        )
        return _parse_settings(await self._client._send(request))

    def versions(
        self,
        workflow: WorkflowRef,
        *,
        named_only: bool = False,
        limit: int | None = None,
    ) -> AsyncPaginator[WorkflowVersion]:
        """A workflow's saved versions, newest first. ``named_only`` keeps
        those a person gave a name. Loop over the result with ``async for``; pages are
        fetched as you go, and ``limit`` stops after that many.
        """
        workflow_id = _workflow_id(workflow)
        limit = check_limit(limit)

        async def fetch_page(
            cursor: str | None, size: int
        ) -> tuple[list[WorkflowVersion], str | None]:
            request = _versions_request(workflow_id, named_only, cursor, size)
            return _parse_versions(await self._client._send(request))

        return AsyncPaginator(fetch_page, limit=limit, noun="versions")


def _parse_list(response: APIResponse) -> list[Workflow]:
    body = expect_object(response, "GET /workflows")
    items = expect_list(
        body.get("workflows"), "GET /workflows field 'workflows'", response
    )
    return [Workflow.from_api(item) for item in items]


def _get_request(workflow: WorkflowRef) -> APIRequest:
    workflow_id = _workflow_id(workflow)
    return APIRequest("GET", f"/workflows/{path_id(workflow_id)}")


def _validate_request(program: Mapping[str, Any]) -> APIRequest:
    # It saves nothing, so it can be sent again whatever happened to it.
    return APIRequest(
        "POST",
        "/workflows/validate",
        body={"program": _program(program)},
        read_only=True,
    )


def _parse_check(response: APIResponse) -> WorkflowCheck:
    return WorkflowCheck.from_api(expect_object(response, "POST /workflows/validate"))


def _create_request(
    name: str, program: Mapping[str, Any], description: str
) -> APIRequest:
    body = {
        "name": _name(name),
        "description": _description(description),
        "program": _program(program),
    }
    return APIRequest(
        "POST",
        "/workflows",
        body=body,
        idempotency_key=new_idempotency_key("workflow-create"),
    )


def _update_request(
    workflow: WorkflowRef,
    program: Mapping[str, Any] | None,
    name: str | None,
    description: str | None,
) -> APIRequest:
    workflow_id = _workflow_id(workflow)
    body = _new_name_and_description(name, description)
    if program is not None:
        body["program"] = _program(program)
    if not body:
        raise ValueError("Nothing to change: give a new program, name or description")
    return APIRequest(
        "PUT",
        f"/workflows/{path_id(workflow_id)}",
        body=body,
        idempotency_key=new_idempotency_key("workflow-update"),
    )


def _edit_request(
    workflow: WorkflowRef,
    operations: Sequence[Mapping[str, Any]],
    name: str | None,
    description: str | None,
) -> APIRequest:
    workflow_id = _workflow_id(workflow)
    if not isinstance(operations, (list, tuple)):
        raise TypeError(
            "operations must be a list of JSON Patch operations, not "
            f"{type(operations).__name__}"
        )
    if not operations:
        raise ValueError("operations is empty: give at least one change to make")
    for index, operation in enumerate(operations):
        if not isinstance(operation, Mapping):
            raise TypeError(
                f"operations[{index}] must be a dict such as "
                '{"op": "replace", "path": "/body/0/...", "value": ...}, not '
                f"{type(operation).__name__}"
            )
    body = _new_name_and_description(name, description)
    body["operations"] = [dict(operation) for operation in operations]
    return APIRequest(
        "PATCH",
        f"/workflows/{path_id(workflow_id)}",
        body=body,
        idempotency_key=new_idempotency_key("workflow-edit"),
    )


def _new_name_and_description(
    name: str | None, description: str | None
) -> dict[str, Any]:
    body: dict[str, Any] = {}
    if name is not None:
        body["name"] = _name(name)
    if description is not None:
        body["description"] = _description(description)
    return body


def _program(program: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(program, Mapping):
        raise TypeError(
            "program must be a dict of the workflow's steps, as Lodol stores "
            f"them (Workflow.program), not {type(program).__name__}"
        )
    return dict(program)


def _name(name: str) -> str:
    if not isinstance(name, str):
        raise TypeError(f"name must be text, not {type(name).__name__}")
    if not name.strip():
        raise ValueError("name is empty")
    return name


def _description(description: str) -> str:
    if not isinstance(description, str):
        raise TypeError(f"description must be text, not {type(description).__name__}")
    return description


def _parse_saved(response: APIResponse, context: str) -> Workflow:
    return Workflow.from_api(expect_object(response, context))


def _delete_request(workflow: WorkflowRef) -> APIRequest:
    # No Idempotency-Key: the API doesn't take one here, so a delete is
    # never sent twice (a second one would say the workflow is gone).
    workflow_id = _workflow_id(workflow)
    return APIRequest("DELETE", f"/workflows/{path_id(workflow_id)}")


def _run_request(
    workflow: WorkflowRef,
    inputs: Mapping[str, Any] | None,
    wait: bool,
    timeout: float | None,
    idempotency_key: str | None,
) -> APIRequest:
    workflow_id = _workflow_id(workflow)
    check_wait_options(wait, timeout)
    body = None
    if inputs is not None:
        if not isinstance(inputs, Mapping):
            raise TypeError(
                "inputs must be a dict of input names to values, "
                f"not {type(inputs).__name__}"
            )
        for name, value in inputs.items():
            if not isinstance(name, str):
                raise TypeError(
                    f"Input names must be text, not {type(name).__name__} ({name!r})"
                )
            try:
                encode_json(value)
            except (TypeError, ValueError) as exc:
                raise TypeError(f"Input {name!r}: {exc}") from None
        body = {"inputs": dict(inputs)}
    return APIRequest(
        "POST",
        f"/workflows/{path_id(workflow_id)}/run-async",
        body=body,
        idempotency_key=idempotency_key_for("workflow-run", idempotency_key),
    )


def _listening(started: Run, workflow: WorkflowRef) -> bool:
    """Whether a run just started is a workflow's trigger listening, which
    never finishes; warned about, since waiting for it would never end."""
    if not started.is_trigger_listener:
        return False
    if not started.workflow_name and isinstance(workflow, Workflow) and workflow.name:
        # An older Lodol doesn't say the workflow's name when it starts a
        # run; the workflow in hand does.
        started = dataclasses.replace(started, workflow_name=workflow.name)
    warn_listening(started, stacklevel=3)
    return True


def _workflow_id(workflow: WorkflowRef) -> str:
    return object_id(workflow, _WORKFLOW_MODELS, "workflow")


def _path(workflow: WorkflowRef, *rest: str) -> str:
    return "/".join(["/workflows", path_id(_workflow_id(workflow)), *rest])


def _turn_on_request(workflow: WorkflowRef) -> APIRequest:
    return APIRequest(
        "POST",
        _path(workflow, "turn-on"),
        idempotency_key=new_idempotency_key("workflow-turn-on"),
    )


def _turn_off_request(workflow: WorkflowRef) -> APIRequest:
    return APIRequest(
        "POST",
        _path(workflow, "turn-off"),
        idempotency_key=new_idempotency_key("workflow-turn-off"),
    )


def _duplicate_request(workflow: WorkflowRef, name: str | None) -> APIRequest:
    body = None if name is None else {"name": _name(name)}
    return APIRequest(
        "POST",
        _path(workflow, "duplicate"),
        body=body,
        idempotency_key=new_idempotency_key("workflow-duplicate"),
    )


def _restore_request(workflow: DeletedWorkflowRef) -> APIRequest:
    workflow_id = object_id(
        workflow, (DeletedWorkflow, TrashItem, *_WORKFLOW_MODELS), "workflow"
    )
    if isinstance(workflow, TrashItem) and workflow.kind != "workflow":
        raise ValueError(
            f"That's a {workflow.kind} in the Trash, not a workflow: restore it "
            f"with lodol.{workflow.kind}s.restore"
        )
    return APIRequest(
        "POST",
        f"/workflows/{path_id(workflow_id)}/restore",
        idempotency_key=new_idempotency_key("workflow-restore"),
    )


def _versions_request(
    workflow_id: str, named_only: bool, cursor: str | None, size: int
) -> APIRequest:
    params: dict[str, str] = {"limit": str(size), "offset": cursor or "0"}
    if named_only:
        params["named_only"] = "true"
    return APIRequest(
        "GET", f"/workflows/{path_id(workflow_id)}/versions", params=params
    )


def _parse_versions(
    response: APIResponse,
) -> tuple[list[WorkflowVersion], str | None]:
    context = "GET /workflows/{id}/versions"
    body = expect_object(response, context)
    items = expect_list(body.get("versions"), f"{context} field 'versions'", response)
    return [WorkflowVersion.from_api(item) for item in items], offset_cursor(body)


def _restore_version_request(workflow: WorkflowRef, version: VersionRef) -> APIRequest:
    version_id = object_id(version, WorkflowVersion, "version")
    return APIRequest(
        "POST",
        _path(workflow, "versions", path_id(version_id), "restore"),
        idempotency_key=new_idempotency_key("workflow-restore-version"),
    )


def _parse_restored_version(response: APIResponse) -> WorkflowVersion:
    body = expect_object(response, "POST /workflows/{id}/versions/{id}/restore")
    # The version the restore saved, which is now the current one.
    return dataclasses.replace(WorkflowVersion.from_api(body), current=True)


def _next_runs_request(workflow: WorkflowRef, count: int | None) -> APIRequest:
    params = None
    if count is not None:
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError("count must be a whole number of 1 or more")
        params = {"count": str(count)}
    return APIRequest("GET", _path(workflow, "next-runs"), params=params)


def _settings_request(workflow: WorkflowRef) -> APIRequest:
    return APIRequest("GET", _path(workflow, "settings"))


def _update_settings_request(
    workflow: WorkflowRef,
    tell_person_it_runs_as: bool | None,
    also_tell: Sequence[str] | None,
    turn_off_after_failures: int | None,
) -> APIRequest:
    body: dict[str, Any] = {}
    if tell_person_it_runs_as is not None:
        if not isinstance(tell_person_it_runs_as, bool):
            raise TypeError("tell_person_it_runs_as must be True or False")
        body["tell_person_it_runs_as"] = tell_person_it_runs_as
    if also_tell is not None:
        if isinstance(also_tell, str) or not isinstance(also_tell, (list, tuple)):
            raise TypeError(
                "also_tell must be a list of email addresses, not "
                f"{type(also_tell).__name__}"
            )
        body["also_tell"] = [
            text(email, "Each address in also_tell") for email in also_tell
        ]
    if turn_off_after_failures is not None:
        if (
            isinstance(turn_off_after_failures, bool)
            or not isinstance(turn_off_after_failures, int)
            or turn_off_after_failures < 0
        ):
            raise ValueError(
                "turn_off_after_failures must be a whole number of 0 (never) or more"
            )
        body["turn_off_after_failures"] = turn_off_after_failures
    if not body:
        raise ValueError(
            "Nothing to change: give tell_person_it_runs_as, also_tell or "
            "turn_off_after_failures"
        )
    return APIRequest(
        "PATCH",
        _path(workflow, "settings"),
        body=body,
        idempotency_key=new_idempotency_key("workflow-settings"),
    )


def _parse_settings(response: APIResponse) -> WorkflowSettings:
    return WorkflowSettings.from_api(
        expect_object(response, "/workflows/{id}/settings")
    )
