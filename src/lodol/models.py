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

    A workflow just saved (by ``workflows.create``, ``update`` or ``edit``)
    also says which version the save made and what it still needs; a
    workflow looked up or listed has ``None`` for those. A
    note on anything Lodol filled in as it saved is in ``raw["note"]``.
    """

    id: str
    name: str
    description: str = ""
    inputs: list[WorkflowInput] = field(default_factory=list, hash=False)
    outputs: list[WorkflowOutput] = field(default_factory=list, hash=False)
    """What a run that succeeds hands back, in ``Run.outputs``."""
    is_draft: bool = False
    starts_from_trigger: bool = False
    """Whether it starts from its own trigger or schedule. Running it only
    sets it listening (``Run.is_trigger_listener``), and each event it
    catches starts a run of its own."""
    created_by: str | None = None
    created_at: dt.datetime | None = None
    updated_at: dt.datetime | None = None
    last_run_at: dt.datetime | None = None
    program: dict[str, Any] | None = field(default=None, repr=False, hash=False)
    """The workflow's steps, as Lodol stores them. ``workflows.get`` and a
    save include it; ``workflows.list`` doesn't."""
    version_id: str | None = None
    """The version the save wrote, as ``Run.version_id`` names the version
    that ran: a new one, or, for an edit soon after the last save, the one
    it saved over. Only a save says."""
    url: str | None = None
    """Where to open it in Lodol."""
    on: bool | None = None
    """For a workflow that starts from its own trigger or schedule, whether
    it is on: listening, so each event or scheduled time starts a run.
    ``None`` for one that runs only when started, and from a Lodol that
    doesn't say."""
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
            # Only an explicit draft is one: a workflow from before drafts
            # existed has no publish state, and runs.
            is_draft=raw.get("publish_state") == "draft",
            starts_from_trigger=bool(raw.get("starts_from_trigger")),
            created_by=_optional_str(raw.get("created_by")),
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
class DeletedWorkflow:
    """The workflow a delete moved to the Trash, with every version of it."""

    id: str
    name: str
    restorable_until: dt.datetime | None = None
    """Until when ``workflows.restore`` can bring it back. ``None`` from a
    Lodol that deleted it for good."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> DeletedWorkflow:
        raw = dict(data)
        return cls(
            id=str(raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            restorable_until=parse_datetime(raw.get("restorable_until")),
            raw=raw,
        )


@dataclass(frozen=True)
class DeletedRun:
    """The run a delete removed, with the runs it started."""

    id: str
    #: The runs it started (its trigger's, or the workflows it called), which
    #: were deleted with it.
    started_runs_deleted: int = 0
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> DeletedRun:
        raw = dict(data)
        started = raw.get("started_runs_deleted")
        return cls(
            id=str(raw.get("execution_id") or ""),
            started_runs_deleted=started if isinstance(started, int) else 0,
            raw=raw,
        )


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
            id=str(raw.get("execution_id") or raw.get("id") or ""),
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
    """``"app"``, ``"email"``, ``"api"`` or ``"timeout"``."""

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
    ``kind`` is ``"approval"`` for an approval and ``"reply"`` otherwise. The
    run waits, with status ``awaiting_approval``, until it gets an answer.
    """

    id: str
    kind: str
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
        kind = str(raw.get("kind") or "approval")
        buttons = raw.get("buttons")
        if not isinstance(buttons, list):
            # From a Lodol older than buttons: the kind says.
            buttons = [] if kind == "reply" else ["Approve", "Reject"]
        written = raw.get("written_answer")
        if not isinstance(written, str) or not written:
            written = "required" if kind == "reply" else "optional"
        return cls(
            id=str(raw.get("id") or ""),
            kind=kind,
            status=str(raw.get("status") or ""),
            title=str(raw.get("title") or ""),
            details=str(raw.get("details") or ""),
            workflow_id=_optional_str(raw.get("workflow_id")),
            workflow_name=_optional_str(raw.get("workflow_name")),
            run_id=_optional_str(raw.get("execution_id")),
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

    limit: int | None = None
    """How many runs a month the plan includes; ``None`` when it doesn't
    limit them."""
    used: int | None = None
    """Runs used this month. ``None`` when the plan doesn't limit them,
    since Lodol doesn't count them then."""
    left: int | None = None
    resets_at: dt.datetime | None = None
    """When the month's runs start again."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Usage:
        raw = dict(data)
        runs = _mapping(raw.get("runs"))
        return cls(
            limit=_optional_int(runs.get("included_each_month")),
            used=_optional_int(runs.get("used")),
            left=_optional_int(runs.get("left")),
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
    app: str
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
    connected_by_you: bool = False
    """Whether the key's member connected it."""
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
            app=str(raw.get("app") or ""),
            app_name=str(raw.get("app_name") or ""),
            name=str(raw.get("name") or ""),
            status=str(raw.get("status") or ""),
            sharing=str(raw.get("sharing") or ""),
            in_use=raw.get("in_use") is True,
            connected_by_you=raw.get("connected_by_you") is True,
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
class DeletedConnection:
    """The connection a delete removed."""

    id: str
    app: str = ""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> DeletedConnection:
        raw = dict(data)
        return cls(id=str(raw.get("id") or ""), app=str(raw.get("app") or ""), raw=raw)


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
            # Searching names it display_name, looking it up name.
            name=str(raw.get("name") or raw.get("display_name") or ""),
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
class Action:
    """Something a workflow's step can do in an app, such as
    ``"slack_send_direct_message"``.

    ``actions.get`` gives the whole of it, with ``path`` (what a program
    calls) and each parameter in ``raw["parameters"]``; ``apps.actions``
    and ``actions.search`` give a summary.
    """

    id: str
    app_name: str = ""
    description: str = ""
    app: str | None = None
    """The app's id, when the answer says it."""
    path: str | None = None
    """What a program's ``api.request`` calls, such as
    ``"/actions/library/stripe/create-coupon"``. Only ``actions.get`` says."""
    parameters: list[str] = field(default_factory=list, hash=False)
    """Its parameters' names, where the answer lists them."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any], *, app: str | None = None) -> Action:
        raw = dict(data)
        parameters = raw.get("parameters")
        names = [
            str(item.get("name") or "") if isinstance(item, Mapping) else str(item)
            for item in (parameters if isinstance(parameters, list) else [])
        ]
        return cls(
            id=str(raw.get("id") or ""),
            app_name=str(raw.get("application") or ""),
            description=str(raw.get("description") or ""),
            app=_optional_str(raw.get("app")) or app,
            path=_optional_str(raw.get("path")),
            parameters=names,
            raw=raw,
        )


@dataclass(frozen=True)
class Trigger:
    """Something that can start a workflow, such as a new payment in Stripe.
    Its parameters, in full, are in ``raw["params"]``."""

    id: str
    name: str = ""
    description: str = ""
    parameters: list[str] = field(default_factory=list, hash=False)
    """Its parameters' names, in the order a program gives them."""
    outputs: dict[str, str] = field(default_factory=dict, hash=False)
    """What each event it catches holds, by name, with what it means."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Trigger:
        raw = dict(data)
        output = _mapping(raw.get("output"))
        return cls(
            id=str(raw.get("id") or ""),
            name=str(raw.get("display_name") or raw.get("name") or ""),
            description=str(raw.get("description") or ""),
            parameters=[
                str(item.get("name") or "") for item in _objects(raw.get("params"))
            ],
            outputs={str(key): str(value) for key, value in output.items()},
            raw=raw,
        )


# ── More of a workflow's life ───────────────────────────────────────────


@dataclass(frozen=True)
class WorkflowSwitch:
    """A workflow that starts from its own trigger or schedule, just turned
    on or off (``workflows.turn_on``, ``workflows.turn_off``)."""

    id: str
    name: str = ""
    on: bool = False
    was_on: bool | None = None
    """Whether it was on before. Only turning it off says."""
    url: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> WorkflowSwitch:
        raw = dict(data)
        return cls(
            id=str(raw.get("workflow_id") or raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            on=raw.get("on") is True,
            was_on=_optional_bool(raw.get("was_on")),
            url=_optional_str(raw.get("url")),
            raw=raw,
        )


@dataclass(frozen=True)
class WorkflowCopy:
    """A copy ``workflows.duplicate`` made: a new workflow, with its own
    ``id``. ``workflows.get(copy)`` has the rest of it."""

    id: str
    name: str = ""
    url: str | None = None
    folder_id: str | None = None
    """The folder it is in, the original's; ``None`` at the top level."""
    copied_from: str | None = None
    """The original's id."""
    apps_to_connect: list[str] = field(default_factory=list, hash=False)
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> WorkflowCopy:
        raw = dict(data)
        original = _mapping(raw.get("copied_from"))
        return cls(
            id=str(raw.get("workflow_id") or raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            url=_optional_str(raw.get("url")),
            folder_id=_optional_str(raw.get("folder_id")),
            copied_from=_optional_str(original.get("workflow_id")),
            apps_to_connect=_texts(raw.get("apps_to_connect")),
            raw=raw,
        )


@dataclass(frozen=True)
class RestoredWorkflow:
    """A workflow ``workflows.restore`` brought back from the Trash, with
    the ``id`` it had."""

    id: str
    name: str = ""
    url: str | None = None
    versions_restored: int = 0
    on: bool = False
    """Whether it is listening again: a workflow that was on when it was
    deleted is turned back on when it can be."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> RestoredWorkflow:
        raw = dict(data)
        return cls(
            id=str(raw.get("workflow_id") or raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            url=_optional_str(raw.get("url")),
            versions_restored=_optional_int(raw.get("versions_restored")) or 0,
            on=raw.get("trigger_on") is True,
            raw=raw,
        )


@dataclass(frozen=True)
class WorkflowVersion:
    """One saved version of a workflow. ``id`` is what ``Run.version_id``
    and ``Workflow.version_id`` name."""

    id: str
    number: int | None = None
    """1 for the first version saved, counting up."""
    current: bool = False
    """Whether it is the version that runs now."""
    name: str | None = None
    """The name a person gave it, such as ``"Before the new form"``."""
    saved_at: dt.datetime | None = None
    saved_by: str | None = None
    """Who saved it, by name."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> WorkflowVersion:
        raw = dict(data)
        return cls(
            id=str(raw.get("version_id") or ""),
            number=_optional_int(raw.get("version")),
            current=raw.get("current") is True,
            name=_optional_str(raw.get("version_name")),
            saved_at=parse_datetime(raw.get("saved_at")),
            saved_by=_optional_str(raw.get("saved_by")),
            raw=raw,
        )


@dataclass(frozen=True)
class NextRuns:
    """When a workflow that runs on a schedule runs next
    (``workflows.next_runs``). Each schedule, with its time zone and its
    times as a person reads them, is in ``raw["schedules"]``."""

    times: list[dt.datetime] = field(default_factory=list, hash=False)
    """Its next run times, soonest first, across all its schedules."""
    on: bool | None = None
    """Whether it is on. One that is off won't run at these times until it
    is turned on."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> NextRuns:
        raw = dict(data)
        times = [
            moment
            for schedule in _objects(raw.get("schedules"))
            for run in _objects(schedule.get("runs"))
            if (moment := parse_datetime(run.get("at"))) is not None
        ]
        return cls(times=sorted(times), on=_optional_bool(raw.get("on")), raw=raw)


@dataclass(frozen=True)
class WorkflowSettings:
    """Who hears when a workflow fails, and when it turns itself off."""

    tell_person_it_runs_as: bool = True
    """Whether the person a failing run ran as is told it failed."""
    also_tell: list[str] = field(default_factory=list, hash=False)
    """The email addresses of the other members told when it fails."""
    turn_off_after_failures: int | None = None
    """It turns itself off after its trigger or schedule starts this many
    runs in a row that fail; 0 for never."""
    can_change: bool = False
    """Whether the key's member may change these."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> WorkflowSettings:
        raw = dict(data)
        also_tell = raw.get("also_tell")
        return cls(
            tell_person_it_runs_as=raw.get("tell_person_it_runs_as") is not False,
            # Lodol takes them as email addresses, and answers with each
            # person's name and address.
            also_tell=[
                str(item.get("email") or "") if isinstance(item, Mapping) else str(item)
                for item in (also_tell if isinstance(also_tell, list) else [])
            ],
            turn_off_after_failures=_optional_int(raw.get("turn_off_after_failures")),
            can_change=raw.get("can_change") is True,
            raw=raw,
        )


# ── Values, folders and the Trash ───────────────────────────────────────


@dataclass(frozen=True)
class TableRow:
    """One row of a table Value: its cells by column name, and where it is.

    Give it back as it is to ``values.replace_row`` or ``values.remove_row``:
    a row someone changed since it was read is then left alone.
    """

    index: int
    row: dict[str, Any] = field(default_factory=dict, hash=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> TableRow:
        row = data.get("row")
        return cls(
            index=_optional_int(data.get("index")) or 0,
            row=dict(row) if isinstance(row, Mapping) else {},
        )


@dataclass(frozen=True)
class Value:
    """Something workflows keep between runs, which they read as
    ``@values.NAME``: a single value (``kind`` ``"text"``, ``"number"`` and
    so on), or a table of rows (``kind`` ``"table"``).

    ``values.get`` gives what it holds: ``value``, or a table's ``rows``.
    ``values.list`` gives a summary, with ``preview`` in place of ``value``
    and no ``rows``. A secret is listed by name alone, with no ``id``: it is
    set in Lodol.
    """

    id: str
    name: str
    kind: str = ""
    value: Any = field(default=None, hash=False)
    preview: str | None = None
    """What it holds, shortened, in a list."""
    columns: list[str] = field(default_factory=list, hash=False)
    """A table's columns, in order."""
    row_count: int | None = None
    """How many rows a table has."""
    rows: list[TableRow] | None = field(default=None, repr=False, hash=False)
    """A table's rows, as many as were asked for; ``None`` where the answer
    didn't include them."""
    applies_to: str | None = None
    """``"all_workflows"`` or ``"chosen_workflows"``."""
    workflow_ids: list[str] = field(default_factory=list, hash=False)
    """The chosen workflows it applies to, those the key's member can see;
    ``raw["other_workflows"]`` counts the rest."""
    workflows_can_change: bool | None = None
    """Whether running workflows may change it, as well as read it."""
    updated_at: dt.datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def is_table(self) -> bool:
        """Whether it is a table of rows."""
        return self.kind == "table" or self.row_count is not None

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Value:
        raw = dict(data)
        rows = raw.get("rows")
        return cls(
            id=str(raw.get("value_id") or raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            kind=str(raw.get("kind") or ""),
            value=raw.get("value"),
            preview=_optional_str(raw.get("preview")),
            columns=_texts(raw.get("columns")),
            row_count=_optional_int(raw.get("row_count")),
            rows=(
                [TableRow.from_api(row) for row in _objects(rows)]
                if isinstance(rows, list)
                else None
            ),
            applies_to=_optional_str(raw.get("applies_to")),
            workflow_ids=[
                str(item.get("workflow_id") or "")
                for item in _objects(raw.get("workflows"))
            ],
            workflows_can_change=_optional_bool(raw.get("workflows_can_change")),
            updated_at=parse_datetime(raw.get("updated_at")),
            raw=raw,
        )


@dataclass(frozen=True)
class FolderItem:
    """Something in a folder: a ``"workflow"``, a ``"folder"``, or another
    kind of thing Lodol keeps in folders (a ``"document"``, a
    ``"website"``)."""

    kind: str
    id: str
    name: str = ""
    url: str | None = None

    @classmethod
    def from_api(cls, data: Mapping[str, Any], kind: str) -> FolderItem:
        return cls(
            kind=kind,
            id=str(data.get(f"{kind}_id") or data.get("id") or ""),
            name=str(data.get("name") or ""),
            url=_optional_str(data.get("url")),
        )


# The lists a folder's contents come in, and the kind of thing in each.
_CONTENTS = (
    ("subfolders", "folder"),
    ("workflows", "workflow"),
    ("documents", "document"),
    ("websites", "website"),
)


@dataclass(frozen=True)
class Folder:
    """A folder of workflows (and other folders).

    ``folders.get`` says what is in it (``contents``); ``folders.list``
    says how many workflows it holds (``workflow_count``).
    """

    id: str
    name: str
    path: str = ""
    """Its place, as in ``"Clients / Acme"``."""
    parent_id: str | None = None
    """The folder it is in; ``None`` at the top level."""
    url: str | None = None
    workflow_count: int | None = None
    contents: list[FolderItem] | None = field(default=None, hash=False)
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Folder:
        raw = dict(data)
        # Looking one up answers with the folder, and what's in it beside it.
        folder = _mapping(raw.get("folder")) or raw
        contents: list[FolderItem] | None = None
        if "folder" in raw:
            contents = [
                FolderItem.from_api(item, kind)
                for key, kind in _CONTENTS
                for item in _objects(raw.get(key))
            ]
        return cls(
            id=str(folder.get("folder_id") or folder.get("id") or ""),
            name=str(folder.get("name") or ""),
            path=str(folder.get("path") or ""),
            parent_id=_optional_str(folder.get("parent_folder_id")),
            url=_optional_str(folder.get("url")),
            workflow_count=_optional_int(folder.get("workflows")),
            contents=contents,
            raw=raw,
        )

    @property
    def workflows(self) -> list[FolderItem]:
        """The workflows in it, when ``contents`` says."""
        return [item for item in self.contents or [] if item.kind == "workflow"]


@dataclass(frozen=True)
class DeletedFolder:
    """The folder a delete moved to the Trash, with all it held."""

    id: str
    name: str = ""
    restorable_until: dt.datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> DeletedFolder:
        raw = dict(data)
        return cls(
            id=str(raw.get("folder_id") or raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            restorable_until=parse_datetime(raw.get("restorable_until")),
            raw=raw,
        )


@dataclass(frozen=True)
class TrashItem:
    """Something in the Trash, which can be restored until
    ``restorable_until`` and is deleted for good after."""

    kind: str
    """``"workflow"`` or ``"folder"`` (with what it held)."""
    id: str
    name: str = ""
    deleted_at: dt.datetime | None = None
    deleted_by: str | None = None
    """Who deleted it, by name."""
    restorable_until: dt.datetime | None = None
    goes_back_to: str = ""
    """Where restoring it puts it: a folder's path, or ``"the top level"``."""
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> TrashItem:
        raw = dict(data)
        kind = str(raw.get("type") or "")
        return cls(
            kind=kind,
            id=str(raw.get(f"{kind}_id") or raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            deleted_at=parse_datetime(raw.get("deleted_at")),
            deleted_by=_optional_str(raw.get("deleted_by")),
            restorable_until=parse_datetime(raw.get("deleted_for_good_at")),
            goes_back_to=str(raw.get("goes_back_to") or ""),
            raw=raw,
        )


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}
