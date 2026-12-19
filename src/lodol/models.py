"""What the API returns, as plain, immutable Python objects.

Models are data only: they hold no connection, so they are safe to log,
compare, cache and pickle, and the same objects come back from ``Lodol`` and
``AsyncLodol``. To act on one, hand it (or its ``id``) to the client, as in
``lodol.runs.wait(run)``.

Every model keeps the response it was built from in ``raw``, so a field the
API adds before the SDK models it is still reachable.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class RunStatus(str, Enum):
    """Where a run is. ``Run.status`` holds one of these values as text, so
    ``run.status == "success"`` and ``run.status == RunStatus.SUCCESS`` agree.
    A status this version doesn't list may still appear, as text."""

    QUEUED = "queued"
    """Waiting for a free slot to start."""
    RUNNING = "running"
    WAITING = "waiting"
    """Set aside by a Wait step until its time comes."""
    AWAITING_APPROVAL = "awaiting_approval"
    """A Request approval step is waiting for someone to answer it."""
    PAUSED = "paused"
    STOPPING = "stopping"
    """Asked to stop, and finishing the step it was on."""
    SUCCESS = "success"
    FAILED = "failed"
    STOPPED = "stopped"

    def __str__(self) -> str:
        return str(self.value)


FINISHED_STATUSES = frozenset(
    {RunStatus.SUCCESS.value, RunStatus.FAILED.value, RunStatus.STOPPED.value}
)


class StepStatus(str, Enum):
    """How a step of a run went. ``Step.status`` holds one of these values as
    text, so ``step.status == "failed"`` and ``step.status ==
    StepStatus.FAILED`` agree. A status this version doesn't list may still
    appear, as text."""

    COMPLETED = "completed"
    FAILED = "failed"
    """It failed. ``Step.error`` says why."""
    CONTINUED = "continued"
    """It failed, but its setting let the run carry on. ``Step.error`` says
    what went wrong."""
    SKIPPED = "skipped"
    """It is turned off, so the run passed over it. ``Step.reason`` says so,
    and it has no ``result``."""

    def __str__(self) -> str:
        return str(self.value)


class ApprovalStatus(str, Enum):
    """Where an approval request is. ``Approval.status`` holds one of these
    values as text."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REPLIED = "replied"
    EXPIRED = "expired"
    """Nobody answered in time, and the step was set to fail."""
    CANCELLED = "cancelled"
    """The run was stopped, or its workflow deleted, before anyone answered."""

    def __str__(self) -> str:
        return str(self.value)


@dataclass(frozen=True)
class WorkflowInput:
    """An input a workflow declares, which a run can be given a value for."""

    name: str
    type: str
    """``"text"``, ``"number"``, ``"boolean"``, ``"list"`` or ``"object"``."""
    required: bool = True
    default: Any = field(default=None, hash=False)
    """The value an optional input takes when a run leaves it out."""
    description: str = ""

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> WorkflowInput:
        return cls(
            name=str(data.get("name") or ""),
            type=str(data.get("type") or "text"),
            required=bool(data.get("required", True)),
            default=data.get("default"),
            description=str(data.get("description") or ""),
        )


@dataclass(frozen=True)
class WorkflowOutput:
    """A value a workflow declares it hands back, which a run that succeeds
    has in ``Run.outputs`` under ``name``."""

    name: str
    type: str
    """``"text"``, ``"number"``, ``"boolean"``, ``"list"`` or ``"object"``."""
    description: str = ""

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> WorkflowOutput:
        return cls(
            name=str(data.get("name") or ""),
            type=str(data.get("type") or "text"),
            description=str(data.get("description") or ""),
        )


@dataclass(frozen=True)
class Workflow:
    """A workflow in the workspace.

    ``id`` stays the same when the workflow is edited, so it is safe to store
    and run later. A draft (``is_draft``) can't be run until it is published.

    Every call that answers with one workflow (looking it up, saving it,
    turning it on or off, copying or restoring it) includes its steps
    (``program``); ``workflows.list`` leaves them out. A save also says
    which version it made and what the workflow still needs; anything else
    has ``None`` for those. A note on anything Lodol filled in as it saved
    is in ``raw["note"]``.
    """

    id: str
    name: str
    description: str = ""
    inputs: list[WorkflowInput] = field(default_factory=list, hash=False)
    outputs: list[WorkflowOutput] = field(default_factory=list, hash=False)
    """What a run that succeeds hands back, in ``Run.outputs``."""
    is_draft: bool = False
    folder_id: str | None = None
    """The folder it is in; ``None`` at the top level."""
    starts_from_trigger: bool = False
    """Whether it starts from its own trigger or schedule. Running it only
    sets it listening (``Run.is_trigger_listener``), and each event it
    catches starts a run of its own."""
    created_by: Person | None = None
    created_at: dt.datetime | None = None
    updated_at: dt.datetime | None = None
    last_run_at: dt.datetime | None = None
    program: dict[str, Any] | None = field(default=None, repr=False, hash=False)
    """The workflow's steps, as Lodol stores them. ``workflows.list``
    leaves them out."""
    version_id: str | None = None
    """The version the save wrote, as ``Run.version_id`` names the version
    that ran: a new one, or, for an edit soon after the last save, the one
    it saved over. Only a save says."""
    url: str | None = None
    """Where to open it in Lodol."""
    on: bool | None = None
    """For a workflow that starts from its own trigger or schedule, whether
    it is on: listening, so each event or scheduled time starts a run.
    ``None`` for one that runs only when started."""
    apps_to_connect: list[str] | None = field(default=None, hash=False)
    """The apps it uses that the key's member has yet to connect in Lodol,
    which it can't run without. Only a save says."""
    trigger_paused: bool | None = None
    """Whether saving the change turned the workflow off: it was listening,
    and listens again, on the new version, once it is run. ``False`` when it
    stayed on or wasn't on. Only ``update`` and ``edit`` say."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Workflow:
        raw = dict(data)
        program = raw.get("program")
        inputs = raw.get("inputs")
        outputs = raw.get("outputs")
        apps = raw.get("apps_to_connect")
        trigger_paused = raw.get("trigger_paused")
        return cls(
            id=str(raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            description=str(raw.get("description") or ""),
            inputs=[
                WorkflowInput.from_api(item)
                for item in (inputs if isinstance(inputs, list) else [])
                if isinstance(item, Mapping)
            ],
            outputs=[
                WorkflowOutput.from_api(item)
                for item in (outputs if isinstance(outputs, list) else [])
                if isinstance(item, Mapping)
            ],
            is_draft=raw.get("draft") is True,
            folder_id=_optional_str(raw.get("folder_id")),
            starts_from_trigger=bool(raw.get("starts_from_trigger")),
            created_by=Person.from_api(raw.get("created_by")),
            created_at=parse_datetime(raw.get("created_at")),
            updated_at=parse_datetime(raw.get("updated_at")),
            last_run_at=parse_datetime(raw.get("last_run_at")),
            program=program if isinstance(program, dict) else None,
            version_id=_optional_str(raw.get("version_id")),
            url=_optional_str(raw.get("url")),
            on=_optional_bool(raw.get("on")),
            apps_to_connect=(
                [str(app) for app in apps] if isinstance(apps, list) else None
            ),
            trigger_paused=(
                trigger_paused if isinstance(trigger_paused, bool) else None
            ),
            raw=raw,
        )


@dataclass(frozen=True)
class WorkflowCheck:
    """What ``workflows.validate`` made of a program: whether Lodol could
    save it, and if not, what to fix (``error``).

    ``raw`` has the rest of what Lodol said about a valid one: a dry run of
    it against mocked apps (``raw["preview"]``), its steps described
    (``raw["steps"]``), and a note on anything it would fill in as it saved
    it (``raw["note"]``).
    """

    valid: bool
    error: str | None = None
    """What to fix, when it isn't valid."""
    warnings: dict[str, Any] = field(default_factory=dict, hash=False)
    """Likely mistakes in a valid program, by kind, such as ``"warning"``
    for one that would do nothing."""
    starts_from_trigger: bool = False
    """Whether it starts from its own trigger or schedule."""
    actions: list[str] = field(default_factory=list, hash=False)
    """The actions it calls, by path, such as
    ``"/actions/library/slack/send-message"``."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> WorkflowCheck:
        raw = dict(data)
        warnings = raw.get("warnings")
        actions = raw.get("actions")
        return cls(
            valid=raw.get("valid") is True,
            error=_optional_str(raw.get("error")),
            warnings=dict(warnings) if isinstance(warnings, Mapping) else {},
            starts_from_trigger=bool(raw.get("has_trigger")),
            actions=(
                [str(action) for action in actions] if isinstance(actions, list) else []
            ),
            raw=raw,
        )


@dataclass(frozen=True)
class Deleted:
    """What a delete removed: a workflow, folder, run, connection or Value.

    ``restorable_until`` is until when it can be brought back from the
    Trash (``workflows.restore``, ``folders.restore``); ``None`` for what
    can't be: runs, connections and Values are gone for good.
    """

    id: str
    restorable_until: dt.datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Deleted:
        raw = dict(data)
        return cls(
            id=str(raw.get("id") or ""),
            restorable_until=parse_datetime(raw.get("restorable_until")),
            raw=raw,
        )


@dataclass(frozen=True)
class Person:
    """Someone in the workspace: who created, saved, deleted or connected
    something."""

    id: str
    name: str = ""

    @classmethod
    def from_api(cls, data: Any) -> Person | None:
        """The person ``data`` names, or ``None`` when it names nobody."""
        if not isinstance(data, Mapping) or not data.get("id"):
            return None
        return cls(id=str(data["id"]), name=str(data.get("name") or ""))


@dataclass(frozen=True)
class Step:
    """What one step of a run did."""

    index: int
    status: str
    """One of :class:`StepStatus`, as text. A step inside a loop reports its
    last pass."""
    result: Any = field(default=None, hash=False)
    error: Any = field(default=None, hash=False)
    """What went wrong, for a step that failed or carried on after failing."""
    reason: str | None = None
    """Why a skipped step didn't run."""
    attempts: int | None = None
    """How many tries the step took, when it retried. ``None`` when Lodol
    didn't say."""

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Step:
        index = data.get("index")
        attempts = data.get("attempts")
        return cls(
            index=index if isinstance(index, int) else -1,
            status=str(data.get("status") or ""),
            result=data.get("result"),
            error=data.get("error"),
            reason=_optional_str(data.get("reason")),
            attempts=(
                attempts
                if isinstance(attempts, int) and not isinstance(attempts, bool)
                else None
            ),
        )


@dataclass(frozen=True)
class RetryOptions:
    """Which retries a run offers (see ``runs.retry``). A run that didn't
    fail offers neither."""

    from_start: bool = False
    """Whether it can be run again from the top, with the data it started
    with. Any failed run can, except one a run calling its workflow started:
    retry that run instead."""
    from_failed_step: bool = False
    """Whether it can pick up at the step that failed, without running the
    steps before it again. A run that failed before Lodol kept where runs
    fail can't."""

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> RetryOptions:
        return cls(
            from_start=bool(data.get("from_start")),
            from_failed_step=bool(data.get("from_failed_step")),
        )


@dataclass(frozen=True)
class Run:
    """One run of a workflow.

    ``workflow_id`` is the workflow's ``id``; ``version_id`` is the version of
    the workflow that ran, which changes as the workflow is edited. ``steps``
    is ``None`` unless step results were asked for (``runs.wait`` asks for
    them by default). ``outputs`` comes with ``runs.get`` and ``runs.wait``
    only, not with ``runs.list``.
    """

    id: str
    status: str
    """One of :class:`RunStatus`, as text."""
    workflow_id: str | None = None
    workflow_name: str | None = None
    version_id: str | None = None
    error: str | None = None
    """Why the run failed, when it did."""
    outputs: dict[str, Any] = field(default_factory=dict, hash=False)
    """What the run handed back, by the names its workflow declares
    (``Workflow.outputs``). Empty until the run succeeds, and for a workflow
    that declares none. An output the run never set is ``None``."""
    is_trigger_listener: bool = False
    """Whether this is a workflow that starts from its own trigger or
    schedule, listening. It never finishes on its own: each event it catches
    starts a run of its own, listed with the rest. Its status reads
    ``"running"`` while it listens."""
    retry_of: str | None = None
    """The id of the run this one retried, when it is a retry. ``None``
    otherwise, and in ``runs.list``, which doesn't say."""
    retry_options: RetryOptions | None = None
    """Which retries this run offers, if it failed. ``None`` when the
    response didn't say: ``runs.get`` and ``runs.wait`` say, ``runs.list``
    doesn't."""
    created_at: dt.datetime | None = None
    started_at: dt.datetime | None = None
    completed_at: dt.datetime | None = None
    url: str | None = None
    """Where to see the run in Lodol."""
    steps: list[Step] | None = field(default=None, repr=False, hash=False)
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def finished(self) -> bool:
        """Whether the run is over: it succeeded, failed or was stopped."""
        return self.status in FINISHED_STATUSES

    @property
    def succeeded(self) -> bool:
        """Whether the run finished successfully."""
        return self.status == RunStatus.SUCCESS.value

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Run:
        raw = dict(data)
        steps = raw.get("steps")
        outputs = raw.get("outputs")
        retry_options = raw.get("retry_options")
        return cls(
            id=str(raw.get("id") or ""),
            status=str(raw.get("status") or ""),
            workflow_id=_optional_str(raw.get("workflow_id")),
            workflow_name=_optional_str(raw.get("workflow_name")),
            version_id=_optional_str(raw.get("version_id")),
            error=_optional_str(raw.get("error")),
            outputs=dict(outputs) if isinstance(outputs, Mapping) else {},
            is_trigger_listener=bool(raw.get("is_trigger_listener")),
            retry_of=_optional_str(raw.get("retry_of")),
            retry_options=(
                RetryOptions.from_api(retry_options)
                if isinstance(retry_options, Mapping)
                else None
            ),
            created_at=parse_datetime(raw.get("created_at")),
            started_at=parse_datetime(raw.get("started_at")),
            completed_at=parse_datetime(raw.get("completed_at")),
            url=_optional_str(raw.get("url")),
            steps=(
                [Step.from_api(step) for step in steps if isinstance(step, Mapping)]
                if isinstance(steps, list)
                else None
            ),
            raw=raw,
        )


@dataclass(frozen=True)
class Decision:
    """How an approval request was answered."""

    decision: str
    """``"approved"``, ``"rejected"`` or ``"replied"``."""
    comment: str = ""
    reply: str = ""
    answer: str = ""
    """The button pressed, as the request labels it: ``"Approve"`` or
    ``"Reject"`` on an approval, one of the request's own ``buttons``
    otherwise (or the one pressed for them when time ran out); ``""`` for a
    written reply."""
    draft: str = ""
    """The request's text as the person left it, when they changed it."""
    decided_by: str = ""
    """Who answered: a person's name (or email), ``"API key '…'"`` for an
    answer sent through the API, or ``"Lodol"`` when a time limit decided."""
    decided_at: dt.datetime | None = None
    via: str | None = None
    """``"app"``, ``"email"``, ``"api"``, ``"teams"`` (a card in Microsoft
    Teams), ``"ai_app"`` (an AI app connected to Lodol) or ``"timeout"``."""

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Decision:
        decided_by = data.get("decided_by")
        who = ""
        if isinstance(decided_by, Mapping):
            who = str(decided_by.get("name") or decided_by.get("email") or "")
        return cls(
            decision=str(data.get("decision") or ""),
            comment=str(data.get("comment") or ""),
            reply=str(data.get("reply") or ""),
            answer=str(data.get("answer") or ""),
            draft=str(data.get("draft") or ""),
            decided_by=who,
            decided_at=parse_datetime(data.get("decided_at")),
            via=_optional_str(data.get("via")),
        )


@dataclass(frozen=True)
class Approval:
    """A run asking for an answer before it carries on.

    It is answered by pressing one of its ``buttons``, with as much writing
    as ``written_answer`` asks for: an approval's are ``"Approve"`` and
    ``"Reject"``; a request with no buttons asks for a written reply alone.
    ``type`` is ``"approval"`` for an approval and ``"reply"`` otherwise. The
    run waits, with status ``awaiting_approval``, until it gets an answer.
    """

    id: str
    type: str
    status: str
    """One of :class:`ApprovalStatus`, as text."""
    title: str = ""
    details: str = ""
    workflow_id: str | None = None
    workflow_name: str | None = None
    run_id: str | None = None
    step_index: int | None = None
    created_at: dt.datetime | None = None
    expires_at: dt.datetime | None = None
    decision: Decision | None = None
    buttons: tuple[str, ...] = ()
    """What the person presses to answer. Empty for a request that asks for
    a written reply."""
    written_answer: str = "optional"
    """How much they write alongside: ``"none"``, ``"optional"`` or
    ``"required"``."""
    draft: str = ""
    """Text the person can change before they answer, as the step gave it."""
    timeout_answer: str = ""
    """The button pressed for them if nobody answers in time, if any."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def pending(self) -> bool:
        """Whether the request is still waiting for an answer."""
        return self.status == ApprovalStatus.PENDING.value

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Approval:
        raw = dict(data)
        decision = raw.get("decision")
        step_index = raw.get("step_index")
        kind = str(raw.get("type") or "approval")
        buttons = raw.get("buttons")
        if not isinstance(buttons, list):
            # Lodol lists them; without that, what its type has.
            buttons = [] if kind == "reply" else ["Approve", "Reject"]
        written = raw.get("written_answer")
        if not isinstance(written, str) or not written:
            written = "required" if kind == "reply" else "optional"
        return cls(
            id=str(raw.get("id") or ""),
            type=kind,
            status=str(raw.get("status") or ""),
            title=str(raw.get("title") or ""),
            details=str(raw.get("details") or ""),
            workflow_id=_optional_str(raw.get("workflow_id")),
            workflow_name=_optional_str(raw.get("workflow_name")),
            run_id=_optional_str(raw.get("run_id")),
            step_index=step_index if isinstance(step_index, int) else None,
            created_at=parse_datetime(raw.get("created_at")),
            expires_at=parse_datetime(raw.get("expires_at")),
            decision=(
                Decision.from_api(decision) if isinstance(decision, Mapping) else None
            ),
            buttons=tuple(str(label) for label in buttons),
            written_answer=written,
            draft=str(raw.get("draft") or ""),
            timeout_answer=str(raw.get("timeout_answer") or ""),
            raw=raw,
        )


def parse_datetime(value: Any) -> dt.datetime | None:
    """An API timestamp as an aware ``datetime`` (UTC when it names no zone),
    or ``None`` when there isn't one."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text[-1] in "Zz":
        # Python before 3.11 doesn't read the "Z" shorthand.
        text = text[:-1] + "+00:00"
    try:
        moment = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return moment


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def _optional_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _optional_int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _texts(value: Any) -> list[str]:
    """A list of text from the API, or an empty one for anything else."""
    return [str(item) for item in value] if isinstance(value, list) else []


def _objects(value: Any) -> list[Mapping[str, Any]]:
    """The objects in a list from the API, skipping anything else."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, Mapping)]


# ── Who the key is ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class Me:
    """Who an API key acts for, in which workspace, and what it may do
    (``lodol.me()``)."""

    workspace_id: str
    workspace_name: str = ""
    workspace_handle: str | None = None
    """The workspace's name in its addresses, as in ``lodol.com/acme``."""
    member_id: str = ""
    """The member who made the key, whom everything it does acts for."""
    member_name: str = ""
    member_email: str = ""
    key_name: str = ""
    key_prefix: str | None = None
    """The start of the key, as the API keys page shows it."""
    scopes: tuple[str, ...] = ()
    """What the key may do, such as ``"workflows:read"``."""
    key_expires_at: dt.datetime | None = None
    """When the key stops working; ``None`` for a key that doesn't."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Me:
        raw = dict(data)
        workspace = _mapping(raw.get("workspace"))
        member = _mapping(raw.get("member"))
        key = _mapping(raw.get("key"))
        return cls(
            workspace_id=str(workspace.get("id") or ""),
            workspace_name=str(workspace.get("name") or ""),
            workspace_handle=_optional_str(workspace.get("handle")),
            member_id=str(member.get("id") or ""),
            member_name=str(member.get("name") or ""),
            member_email=str(member.get("email") or ""),
            key_name=str(key.get("name") or ""),
            key_prefix=_optional_str(key.get("prefix")),
            scopes=tuple(_texts(key.get("scopes"))),
            key_expires_at=parse_datetime(key.get("expires_at")),
            raw=raw,
        )


@dataclass(frozen=True)
class Usage:
    """The workspace's runs this month (``lodol.usage()``)."""

    used: int = 0
    """Runs used this month."""
    limit: int | None = None
    """How many runs a month the plan includes; ``None`` when it doesn't
    limit them."""
    remaining: int | None = None
    """Runs left this month; ``None`` when the plan doesn't limit them."""
    resets_at: dt.datetime | None = None
    """When the month's runs start again; ``None`` when the plan doesn't
    limit them."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Usage:
        raw = dict(data)
        runs = _mapping(raw.get("runs"))
        return cls(
            used=_optional_int(runs.get("used")) or 0,
            limit=_optional_int(runs.get("limit")),
            remaining=_optional_int(runs.get("remaining")),
            resets_at=parse_datetime(runs.get("resets_at")),
            raw=raw,
        )


# ── Connections and the catalog ─────────────────────────────────────────


@dataclass(frozen=True)
class ConnectionTest:
    """What an app said the last time a connection was tested."""

    outcome: str
    """``"working"``, ``"failed"`` or ``"unknown"`` (the app has no safe way
    to test it)."""
    message: str = ""
    tested_at: dt.datetime | None = None

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> ConnectionTest:
        return cls(
            outcome=str(data.get("outcome") or ""),
            message=str(data.get("message") or ""),
            tested_at=parse_datetime(data.get("tested_at")),
        )


@dataclass(frozen=True)
class Connection:
    """One signed-in account or saved key for an app, such as the
    workspace's Stripe key. It never carries the credentials themselves."""

    id: str
    app_id: str
    """The app's id, such as ``"stripe"``."""
    app_name: str = ""
    name: str = ""
    status: str = ""
    """``"connected"``, ``"needs_sign_in"`` (never signed in, or signed in
    once and lapsed since) or ``"failing"``."""
    sharing: str = ""
    """``"personal"`` (only your own runs use it), ``"workspace"``
    (everyone's do) or ``"roles"`` (some roles', as set in Lodol)."""
    in_use: bool = False
    """Whether it is the one the key's member's runs use for its app, when
    there are several."""
    connected_by: Person | None = None
    last_test: ConnectionTest | None = None
    expires_at: dt.datetime | None = None
    created_at: dt.datetime | None = None
    updated_at: dt.datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Connection:
        raw = dict(data)
        last_test = raw.get("last_test")
        return cls(
            id=str(raw.get("id") or ""),
            app_id=str(raw.get("app_id") or ""),
            app_name=str(raw.get("app_name") or ""),
            name=str(raw.get("name") or ""),
            status=str(raw.get("status") or ""),
            sharing=str(raw.get("sharing") or ""),
            in_use=raw.get("in_use") is True,
            connected_by=Person.from_api(raw.get("connected_by")),
            last_test=(
                ConnectionTest.from_api(last_test)
                if isinstance(last_test, Mapping)
                else None
            ),
            expires_at=parse_datetime(raw.get("expires_at")),
            created_at=parse_datetime(raw.get("created_at")),
            updated_at=parse_datetime(raw.get("updated_at")),
            raw=raw,
        )


@dataclass(frozen=True)
class Credential:
    """One of the credentials an app takes, by ``id``, in
    ``connections.create(app, {id: ...})``."""

    id: str
    label: str = ""
    required: bool = True
    hint: str = ""
    options: list[dict[str, Any]] = field(default_factory=list, hash=False)
    """The values it can take, for one with a fixed set."""

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Credential:
        return cls(
            id=str(data.get("id") or ""),
            label=str(data.get("label") or ""),
            required=data.get("required") is not False,
            hint=str(data.get("hint") or ""),
            options=[dict(option) for option in _objects(data.get("options"))],
        )


@dataclass(frozen=True)
class App:
    """An app Lodol connects to.

    ``apps.get`` says how it connects (``connects``, ``credentials`` and
    ``connect_url``); ``apps.search`` says whether the key's member has
    connected it (``connected``) and its ``categories``. What a call didn't
    say is ``None``.
    """

    id: str
    name: str = ""
    description: str = ""
    categories: list[str] = field(default_factory=list, hash=False)
    connected: bool | None = None
    connects: str | None = None
    """``"with_credentials"``, which ``connections.create`` takes, or
    ``"by_signing_in"``, which takes a browser: at ``connect_url``."""
    credentials: list[Credential] | None = field(default=None, hash=False)
    connect_url: str | None = None
    """Where to connect an app that connects by signing in."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> App:
        raw = dict(data)
        credentials = raw.get("credentials")
        return cls(
            id=str(raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            description=str(raw.get("description") or ""),
            categories=_texts(raw.get("categories")),
            connected=_optional_bool(raw.get("connected")),
            connects=_optional_str(raw.get("connects")),
            credentials=(
                [Credential.from_api(item) for item in _objects(credentials)]
                if isinstance(credentials, list)
                else None
            ),
            connect_url=_optional_str(raw.get("connect_url")),
            raw=raw,
        )


@dataclass(frozen=True)
class Parameter:
    """A parameter an action or a trigger takes. Anything more Lodol says
    of it (its options, its default) is in ``raw``."""

    name: str
    type: str = ""
    required: bool = False
    description: str = ""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Parameter:
        raw = dict(data)
        return cls(
            name=str(raw.get("name") or ""),
            type=str(raw.get("type") or ""),
            required=raw.get("required") is True,
            description=str(raw.get("description") or ""),
            raw=raw,
        )


def _parameters(value: Any) -> list[Parameter] | None:
    if not isinstance(value, list):
        return None
    return [Parameter.from_api(item) for item in _objects(value)]


@dataclass(frozen=True)
class Action:
    """Something a workflow's step can do in an app, such as
    ``"stripe_create_coupon"``.

    ``actions.get`` gives the whole of it: its ``path``, its ``parameters``
    and what it returns (``returns``, a JSON schema). ``apps.actions`` and
    ``actions.search`` give a summary, with ``None`` for those.
    """

    id: str
    app_id: str = ""
    app_name: str = ""
    description: str = ""
    connected: bool | None = None
    """Whether the key's member has connected its app, where the answer
    says."""
    path: str | None = None
    """How a workflow names the action, such as
    ``"/actions/library/stripe/create-coupon"``."""
    parameters: list[Parameter] | None = field(default=None, hash=False)
    returns: dict[str, Any] | None = field(default=None, repr=False, hash=False)
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Action:
        raw = dict(data)
        returns = raw.get("returns")
        return cls(
            id=str(raw.get("id") or ""),
            app_id=str(raw.get("app_id") or ""),
            app_name=str(raw.get("app_name") or ""),
            description=str(raw.get("description") or ""),
            connected=_optional_bool(raw.get("connected")),
            path=_optional_str(raw.get("path")),
            parameters=_parameters(raw.get("parameters")),
            returns=dict(returns) if isinstance(returns, Mapping) else None,
            raw=raw,
        )


@dataclass(frozen=True)
class Trigger:
    """Something that can start a workflow, such as a new payment in Stripe.

    ``triggers.get`` gives its ``parameters`` and ``outputs``;
    ``triggers.search`` and ``apps.triggers`` a summary, with ``None`` for
    those.
    """

    id: str
    name: str = ""
    app_id: str = ""
    app_name: str = ""
    description: str = ""
    parameters: list[Parameter] | None = field(default=None, hash=False)
    outputs: dict[str, str] | None = field(default=None, hash=False)
    """What each event it catches holds, by name, with what it means."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Trigger:
        raw = dict(data)
        output = raw.get("output")
        return cls(
            id=str(raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            app_id=str(raw.get("app_id") or ""),
            app_name=str(raw.get("app_name") or ""),
            description=str(raw.get("description") or ""),
            parameters=_parameters(raw.get("parameters")),
            outputs=(
                {str(key): str(value) for key, value in output.items()}
                if isinstance(output, Mapping)
                else None
            ),
            raw=raw,
        )


# ── More of a workflow's life ───────────────────────────────────────────


@dataclass(frozen=True)
class WorkflowVersion:
    """One saved version of a workflow. ``id`` is what ``Run.version_id``
    and ``Workflow.version_id`` name."""

    id: str
    workflow_id: str = ""
    number: int | None = None
    """1 for the first version saved, counting up."""
    name: str | None = None
    """What a person called the version, such as ``"Before the new form"``;
    ``None`` when nobody did."""
    workflow_name: str = ""
    """The workflow's name as this version had it."""
    current: bool = False
    """Whether it is the version that runs now."""
    saved_at: dt.datetime | None = None
    saved_by: Person | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> WorkflowVersion:
        raw = dict(data)
        return cls(
            id=str(raw.get("id") or ""),
            workflow_id=str(raw.get("workflow_id") or ""),
            number=_optional_int(raw.get("number")),
            name=_optional_str(raw.get("name")),
            workflow_name=str(raw.get("workflow_name") or ""),
            current=raw.get("current") is True,
            saved_at=parse_datetime(raw.get("saved_at")),
            saved_by=Person.from_api(raw.get("saved_by")),
            raw=raw,
        )


@dataclass(frozen=True)
class WorkflowSettings:
    """Who hears when a workflow fails, and when it turns itself off."""

    workflow_id: str = ""
    tell_person_it_runs_as: bool = True
    """Whether the person a failing run ran as is told it failed."""
    also_tell: list[str] = field(default_factory=list, hash=False)
    """The email addresses of the other members told when it fails."""
    turn_off_after_failures: int | None = None
    """It turns itself off after its trigger or schedule starts this many
    runs in a row that fail; 0 for never."""
    turned_off_for_failing: dict[str, Any] | None = field(default=None, hash=False)
    """When it turned itself off for failing, how many runs in a row
    failed, the last error and the last run's id; ``None`` when it hasn't
    (or has been turned on since)."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> WorkflowSettings:
        raw = dict(data)
        turned_off = raw.get("turned_off_for_failing")
        return cls(
            workflow_id=str(raw.get("workflow_id") or ""),
            tell_person_it_runs_as=raw.get("tell_person_it_runs_as") is not False,
            also_tell=_texts(raw.get("also_tell")),
            turn_off_after_failures=_optional_int(raw.get("turn_off_after_failures")),
            turned_off_for_failing=(
                dict(turned_off) if isinstance(turned_off, Mapping) else None
            ),
            raw=raw,
        )


# ── Values, folders and the Trash ───────────────────────────────────────


@dataclass(frozen=True)
class TableRow:
    """One row of a table Value: its cells by column name (``data``), and
    where it is (``index``).

    Give it back as ``values.rows`` gave it to ``values.replace_row`` or
    ``values.remove_row``:
    a row someone changed since it was read is then left alone.
    """

    index: int
    data: dict[str, Any] = field(default_factory=dict, hash=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> TableRow:
        cells = data.get("data")
        return cls(
            index=_optional_int(data.get("index")) or 0,
            data=dict(cells) if isinstance(cells, Mapping) else {},
        )


@dataclass(frozen=True)
class Value:
    """Something workflows keep between runs, which they read as
    ``@values.NAME``: a single value (``type`` ``"text"``, ``"number"``,
    ``"boolean"``, ``"list"`` or ``"object"``, or ``None`` when it holds
    nothing) or a table of rows (``type``
    ``"table"``, with ``columns`` and ``row_count``; ``values.rows`` lists
    its rows).

    ``values.get`` gives a single value's ``value``; ``values.list``
    leaves it out, and ``updated_at``. Secrets aren't listed: they are set
    in Lodol.
    """

    id: str
    name: str
    type: str | None = None
    value: Any = field(default=None, hash=False)
    columns: list[str] = field(default_factory=list, hash=False)
    """A table's columns, in order."""
    row_count: int | None = None
    """How many rows a table has."""
    applies_to: str | None = None
    """``"all_workflows"`` or ``"chosen_workflows"``."""
    workflow_ids: list[str] = field(default_factory=list, hash=False)
    """The chosen workflows it applies to, those the key's member can see:
    up to 5 in ``values.list``, up to 50 in ``values.get``. Their names are
    in ``raw["workflows"]``."""
    workflows_can_change: bool | None = None
    """Whether running workflows may change it, as well as read it."""
    updated_at: dt.datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def is_table(self) -> bool:
        """Whether it is a table of rows."""
        return self.type == "table"

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Value:
        raw = dict(data)
        return cls(
            id=str(raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            # Lodol says "null" for a Value that holds nothing.
            type=None if raw.get("type") == "null" else _optional_str(raw.get("type")),
            value=raw.get("value"),
            columns=_texts(raw.get("columns")),
            row_count=_optional_int(raw.get("row_count")),
            applies_to=_optional_str(raw.get("applies_to")),
            workflow_ids=[
                str(item.get("id") or "") for item in _objects(raw.get("workflows"))
            ],
            workflows_can_change=_optional_bool(raw.get("workflows_can_change")),
            updated_at=parse_datetime(raw.get("updated_at")),
            raw=raw,
        )


@dataclass(frozen=True)
class FolderItem:
    """A workflow or folder in a folder, or one a move moved. ``type`` says
    which: ``"workflow"`` or ``"folder"``."""

    type: str
    id: str
    name: str = ""
    url: str | None = None

    @classmethod
    def from_api(cls, data: Mapping[str, Any], type_: str | None = None) -> FolderItem:
        return cls(
            type=str(type_ or data.get("type") or ""),
            id=str(data.get("id") or ""),
            name=str(data.get("name") or ""),
            url=_optional_str(data.get("url")),
        )


@dataclass(frozen=True)
class Folder:
    """A folder of workflows (and other folders).

    ``folders.get`` and the calls that answer with one folder say what is
    in it (``folders`` and ``workflows``); ``folders.list`` has ``None`` for
    those, and says how many (``folder_count``, ``workflow_count``).
    """

    id: str
    name: str
    path: str = ""
    """Its place, as in ``"Clients / Acme"``."""
    parent_folder_id: str | None = None
    """The folder it is in; ``None`` at the top level."""
    url: str | None = None
    workflow_count: int | None = None
    folder_count: int | None = None
    folders: list[FolderItem] | None = field(default=None, hash=False)
    """The folders in it."""
    workflows: list[FolderItem] | None = field(default=None, hash=False)
    """The workflows in it."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Folder:
        raw = dict(data)
        folders = raw.get("folders")
        workflows = raw.get("workflows")
        return cls(
            id=str(raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            path=str(raw.get("path") or ""),
            parent_folder_id=_optional_str(raw.get("parent_folder_id")),
            url=_optional_str(raw.get("url")),
            workflow_count=_optional_int(raw.get("workflow_count")),
            folder_count=_optional_int(raw.get("folder_count")),
            folders=(
                [FolderItem.from_api(item, "folder") for item in _objects(folders)]
                if isinstance(folders, list)
                else None
            ),
            workflows=(
                [FolderItem.from_api(item, "workflow") for item in _objects(workflows)]
                if isinstance(workflows, list)
                else None
            ),
            raw=raw,
        )


@dataclass(frozen=True)
class TrashItem:
    """Something in the Trash, which can be restored until
    ``restorable_until`` and is deleted for good after."""

    type: str
    """``"workflow"``, ``"folder"`` (with what it held), ``"document"`` or
    ``"website"``. Documents and websites are restored in Lodol."""
    id: str
    name: str = ""
    deleted_at: dt.datetime | None = None
    deleted_by: Person | None = None
    restorable_until: dt.datetime | None = None
    restores_to: str = ""
    """Where restoring it puts it: a folder's path, or ``"the top level"``."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> TrashItem:
        raw = dict(data)
        return cls(
            type=str(raw.get("type") or ""),
            id=str(raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            deleted_at=parse_datetime(raw.get("deleted_at")),
            deleted_by=Person.from_api(raw.get("deleted_by")),
            restorable_until=parse_datetime(raw.get("restorable_until")),
            restores_to=str(raw.get("restores_to") or ""),
            raw=raw,
        )


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}
