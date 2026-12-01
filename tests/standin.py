"""A small stand-in for the Developer API, served over a real socket.

It behaves as the server's own code does: its errors (each with an
``error_code``), its cursors, its ``X-Request-Id`` on every answer, and its
Idempotency-Key handling (in flight: 409 + Retry-After; done: the first
answer replayed; reused for something else: 422).
"""

from __future__ import annotations

import copy

import datetime as dt
import hashlib
import itertools
import json
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from lodol import constants

KEY = "sk_live_e2e"


class StandIn:
    """What the stand-in server knows and has seen."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.workflows: dict[str, dict[str, Any]] = {
            "665f": {
                "id": "665f",
                "name": "Monthly report",
                "description": "",
                "publish_state": "published",
                "inputs": [
                    {
                        "name": "client",
                        "type": "text",
                        "required": True,
                        "default": None,
                        "description": "",
                    }
                ],
                "outputs": [{"name": "total", "type": "number", "description": ""}],
            },
            "7a1c": {
                "id": "7a1c",
                "name": "Always fails",
                "inputs": [],
                "outputs": [],
            },
            # Starts from its own trigger: running it sets it listening.
            "9b2e": {
                "id": "9b2e",
                "name": "New invoices",
                "inputs": [],
                "outputs": [],
                "starts_from_trigger": True,
            },
            # Its runs ask for approval before they pay, once for each of
            # "asks", and say whether they paid.
            "4e8d": {
                "id": "4e8d",
                "name": "Pay invoice",
                "inputs": [],
                "outputs": [{"name": "paid", "type": "boolean", "description": ""}],
                "asks": ["Pay invoice #4471?"],
            },
            # Its accounting system is down the first time it runs; a retry
            # gets through.
            "5c3d": {
                "id": "5c3d",
                "name": "Sync invoices",
                "inputs": [],
                "outputs": [{"name": "synced", "type": "number", "description": ""}],
            },
        }
        # Newest first, as the API lists them.
        self.runs: list[dict[str, Any]] = []
        self.polls: dict[str, int] = {}
        self.idempotency: dict[str, dict[str, Any]] = {}
        self.approvals: list[dict[str, Any]] = [
            {
                "id": "a2",
                "kind": "reply",
                "status": "pending",
                "title": "PO number?",
                "execution_id": "r0",
                "workflow_id": "665f",
            },
            {
                "id": "a1",
                "kind": "approval",
                "status": "pending",
                "title": "Send the invoice?",
                "execution_id": "r0",
                "workflow_id": "665f",
            },
        ]
        # Workflows the key's member can't see: their approval requests are
        # left out after a page is read, as the server leaves them out.
        self.hidden_workflows: set[str] = set()
        # False for an older Lodol, which lists approval requests from every
        # run and workflow whatever execution_id and workflow_id say.
        self.filters_approvals = True
        self.next_approval_id = 3
        # What the key may do. Without workflows:write it can't create or
        # change workflows.
        self.scopes = {
            "workflows:read",
            "workflows:write",
            "workflows:execute",
            "workflows:delete",
            "executions:read",
            "executions:delete",
        }
        # The apps the key's member has connected in Lodol.
        self.connected_apps = {"slack"}
        self.next_workflow_id = 1
        self.headers_seen: list[dict[str, str]] = []
        self.slow_seconds = 0.0
        # How long starting a run takes, during which a retry under the same
        # Idempotency-Key hears 409 + Retry-After, as from the server.
        self.start_seconds = 0.0
        self.in_flight_retry_after = "5"
        self.next_id = 1
        # Its own counter: a reply is often sent with ``lock`` already held.
        self.request_numbers = itertools.count(1)
        self.scopes |= {
            "values:read",
            "values:write",
            "connections:read",
            "connections:write",
        }
        # Connections, newest first, as the API lists them.
        self.connections: list[dict[str, Any]] = [
            {
                "id": "6a2b",
                "app": "slack",
                "app_name": "Slack",
                "name": "Acme's Slack",
                "status": "connected",
                "sharing": "workspace",
                "in_use": True,
                "connected_by_you": False,
                "last_test": None,
                "expires_at": None,
                "created_at": "2026-10-01T09:00:00+00:00",
                "updated_at": "2026-10-01T09:00:00+00:00",
            }
        ]
        self.values: dict[str, dict[str, Any]] = {
            "6a1f": {
                "value_id": "6a1f",
                "name": "price_list",
                "kind": "table",
                "applies_to": "all_workflows",
                "workflows_can_change": False,
                "columns": ["item", "price"],
                "rows": [{"item": "tea", "price": 4}, {"item": "cake", "price": 6}],
            }
        }
        self.folders: dict[str, dict[str, Any]] = {}
        # Deleted workflows and folders, newest first, and what each held.
        self.trash: list[dict[str, Any]] = []
        self.next_thing = 1


class Handler(BaseHTTPRequestHandler):
    server: Server
    # Every value of each query parameter, for those that repeat.
    query_lists: dict[str, list[str]]

    def log_message(self, *_args: Any) -> None:  # keep test output clean
        pass

    # ── plumbing ──

    def _reply(
        self, status: int, body: Any = None, headers: dict[str, str] | None = None
    ) -> None:
        if status >= 400 and isinstance(body, dict) and not body.get("error_code"):
            # The code for its kind, as the server gives any refusal that
            # names nothing more exact.
            body = {
                **body,
                "error_code": _FALLBACK_CODES.get(status, "invalid_request"),
            }
        data = b"" if body is None else json.dumps(body).encode()
        request_id = f"req_{next(self.server.state.request_numbers):032x}"
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Request-Id", request_id)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def _error(self, status: int, message: str, **extra: Any) -> None:
        self._reply(status, {"error": message, **extra})

    def _handle(self) -> None:
        state = self.server.state
        with state.lock:
            state.headers_seen.append(dict(self.headers))
        if state.slow_seconds:
            time.sleep(state.slow_seconds)
        token = self.headers.get("Authorization", "")
        if not token.startswith("Bearer "):
            return self._error(
                401,
                "Missing or malformed Authorization header",
                error_code="missing_api_key",
            )
        if token != f"Bearer {KEY}":
            return self._error(
                401, "Invalid or expired API key", error_code="invalid_api_key"
            )
        url = urlsplit(self.path)
        parts = [p for p in url.path.split("/") if p][2:]  # drop "api", "v1"
        self.query_lists = parse_qs(url.query)
        query = {k: v[0] for k, v in self.query_lists.items()}
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        with state.lock:
            self._route(state, self.command, parts, query, raw)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _handle

    # ── the API ──

    def _route(
        self,
        state: StandIn,
        method: str,
        parts: list[str],
        query: dict[str, str],
        raw: bytes,
    ) -> None:
        if self._more(state, method, parts, query, raw):
            return None
        if method == "GET" and parts == ["workflows"]:
            return self._reply(
                200, {"workflows": [_shown(w) for w in state.workflows.values()]}
            )
        if method == "POST" and parts == ["workflows", "validate"]:
            if self._may_write(state):
                self._reply(*self._validate(raw))
            return None
        if method == "POST" and parts == ["workflows"]:
            if self._may_write(state):
                self._idempotent(state, raw, lambda: self._create(state, raw))
            return None
        if (
            method in ("PUT", "PATCH")
            and parts[:1] == ["workflows"]
            and len(parts) == 2
        ):
            if self._may_write(state):
                self._idempotent(
                    state, raw, lambda: self._change(state, method, parts[1], raw)
                )
            return None
        if parts[:1] == ["workflows"] and len(parts) == 2:
            workflow = state.workflows.get(parts[1])
            if workflow is None:
                return self._error(404, "Workflow not found")
            if method == "GET":
                return self._reply(200, _shown(workflow, program=True))
            del state.workflows[parts[1]]
            self._withdraw(
                state, because="The workflow was deleted.", workflow_id=parts[1]
            )
            _to_trash(state, "workflow", workflow)
            return self._reply(
                200,
                {
                    "id": workflow["id"],
                    "name": workflow["name"],
                    "deleted": True,
                    "in_trash": True,
                    "restorable_until": _RESTORABLE_UNTIL,
                },
            )
        if (
            method == "POST"
            and parts[:1] == ["workflows"]
            and parts[2:] == ["run-async"]
        ):
            return self._idempotent(
                state, raw, lambda: self._start_run(state, parts[1], raw)
            )
        if method == "GET" and parts == ["executions"]:
            runs = state.runs
            if "workflow_id" in query:
                runs = [r for r in runs if r["workflow_id"] == query["workflow_id"]]
            try:
                runs = self._filtered(runs, query, self.query_lists)
            except ValueError as exc:
                return self._error(400, str(exc))
            if "after" in query:
                ids = [r["execution_id"] for r in runs]
                runs = runs[ids.index(query["after"]) + 1 :]
            limit = min(int(query.get("limit", 20)), 100)
            return self._reply(
                200, {"executions": [self._listed(r) for r in runs[:limit]]}
            )
        if parts[:1] == ["executions"] and len(parts) >= 2:
            run = next((r for r in state.runs if r["execution_id"] == parts[1]), None)
            if run is None:
                return self._error(404, "Execution not found")
            if method == "DELETE" and len(parts) == 2:
                if run["status"] not in ("success", "failed", "stopped"):
                    return self._error(
                        409,
                        "Stop this run before deleting it.",
                        error_code="run_not_finished",
                    )
                state.runs.remove(run)
                return self._reply(
                    200,
                    {
                        "execution_id": run["execution_id"],
                        "deleted": True,
                        "started_runs_deleted": 0,
                    },
                )
            if method == "POST" and parts[2:] == ["retry"]:
                return self._idempotent(
                    state, raw, lambda: self._retry(state, run, raw)
                )
            if method == "POST" and parts[2:] == ["stop"]:
                return self._idempotent(state, raw, lambda: self._stop(state, run))
            self._advance(state, run)
            body = self._detail(run)
            if query.get("include_step_results") == "true":
                body["steps"] = run["steps"]
            return self._reply(200, body)
        if method == "GET" and parts == ["approvals"]:
            wanted = query.get("status", "pending")
            items = [
                a
                for a in state.approvals
                if wanted == "all"
                or (a["status"] == "pending") == (wanted == "pending")
            ]
            if state.filters_approvals and "execution_id" in query:
                items = [a for a in items if a["execution_id"] == query["execution_id"]]
            if state.filters_approvals and "workflow_id" in query:
                # Its family id, or any version's.
                family = query["workflow_id"].removeprefix("v")
                items = [a for a in items if a["workflow_id"] == family]
            limit = int(query.get("limit", 20))
            if "before" in query:
                ids = [a["id"] for a in items]
                items = items[ids.index(query["before"]) + 1 :]
            read = items[:limit]
            return self._reply(
                200,
                {
                    "approvals": [a for a in read if self._reachable(state, a)],
                    # The last one read, reported or not, so paging goes on
                    # past a page that was all left out.
                    "next_before": read[-1]["id"] if len(read) == limit else None,
                },
            )
        if method == "GET" and parts[:1] == ["approvals"] and len(parts) == 2:
            approval = self._approval(state, parts[1])
            if approval is None:
                return self._error(404, "Approval request not found")
            return self._reply(200, approval)
        if (
            method == "POST"
            and parts[:1] == ["approvals"]
            and parts[2:] == ["decision"]
        ):
            return self._idempotent(
                state, raw, lambda: self._decide(state, parts[1], raw)
            )
        return self._error(404, "Not found")

    def _more(
        self,
        state: StandIn,
        method: str,
        parts: list[str],
        query: dict[str, str],
        raw: bytes,
    ) -> bool:
        """The endpoints served by Lodol's AI tools, and connections: True
        when it answered."""
        return more_routes(self, state, method, parts, query, raw)

    def _idempotent(
        self, state: StandIn, raw: bytes, handler: Callable[[], tuple[int, Any]]
    ) -> None:
        key = self.headers.get("Idempotency-Key")
        if key is None:
            status, body = handler()
            return self._reply(status, body)
        fingerprint = hashlib.sha256(
            self.command.encode() + self.path.encode() + raw
        ).hexdigest()
        entry = state.idempotency.get(key)
        if entry is not None:
            if entry["fingerprint"] != fingerprint:
                return self._error(
                    422,
                    "This Idempotency-Key has already been used for a different "
                    "request. Reuse a key only for identical retries.",
                    error_code="idempotency_key_reused",
                )
            if entry["state"] == "processing":
                return self._reply(
                    409,
                    {
                        "error": "A request with this Idempotency-Key is currently "
                        "being processed. Please retry later.",
                        "error_code": "request_in_progress",
                    },
                    {"Retry-After": state.in_flight_retry_after},
                )
            return self._reply(
                entry["status"], entry["body"], {"X-Idempotent-Replayed": "true"}
            )
        state.idempotency[key] = {"state": "processing", "fingerprint": fingerprint}
        if state.start_seconds:
            # Slow work, during which other requests are answered.
            state.lock.release()
            try:
                time.sleep(state.start_seconds)
            finally:
                state.lock.acquire()
        status, body = handler()
        if 200 <= status < 300:
            state.idempotency[key] = {
                "state": "done",
                "fingerprint": fingerprint,
                "status": status,
                "body": body,
            }
        else:
            del state.idempotency[key]
        self._reply(status, body)

    def _start_run(
        self, state: StandIn, workflow_id: str, raw: bytes
    ) -> tuple[int, Any]:
        workflow = state.workflows.get(workflow_id)
        if workflow is None:
            return 404, {"error": "Workflow not found"}
        body = json.loads(raw) if raw.strip() else {}
        inputs = body.get("inputs") or {}
        if workflow["inputs"] and "client" not in inputs:
            return 400, {
                "error": f"'{workflow['name']}' needs a value for its 'client' input.",
                "error_code": "invalid_inputs",
            }
        run = self._new_run(state, workflow_id, workflow["name"], inputs)
        started: dict[str, Any] = {
            "execution_id": run["execution_id"],
            "workflow_id": workflow_id,
            "version_id": run["version_id"],
            "workflow_name": workflow["name"],
            "status": "queued",
            "created_at": "2026-10-13T09:00:00+00:00",
            "is_trigger_listener": run["listening"],
            "url": _run_url(run),
        }
        if run["listening"]:
            started.update(status="running", is_trigger_workflow=True)
        return 202, started

    @staticmethod
    def _new_run(
        state: StandIn,
        workflow_id: str,
        workflow_name: str,
        inputs: dict[str, Any],
        *,
        retry_of: str | None = None,
    ) -> dict[str, Any]:
        run_id = f"r{state.next_id}"
        state.next_id += 1
        workflow = state.workflows.get(workflow_id) or {}
        failure = _FAILURES.get(workflow_id)
        if workflow_id == "5c3d" and retry_of is not None:
            failure = None  # The accounting system is back.
        listening = bool(workflow.get("starts_from_trigger"))
        if listening:
            workflow["on"] = True  # Running it turns it on.
        run: dict[str, Any] = {
            "execution_id": run_id,
            "workflow_id": workflow_id,
            "version_id": workflow.get("version_id", "v" + workflow_id),
            "workflow_name": workflow_name,
            "status": "running" if listening else "queued",
            "created_at": "2026-10-13T09:00:00+00:00",
            "started_at": None,
            "completed_at": None,
            "error": None,
            "outputs": {},
            "is_trigger_listener": listening,
            "retry_of": retry_of,
            "failure": failure,
            # Whether, once it fails, it keeps where it failed, so it can be
            # retried from there. A run from before runs kept it can't.
            "kept_where_it_failed": True,
            "listening": listening,
            "inputs": inputs,
            "steps": [
                {
                    "index": 0,
                    "status": "failed" if failure else "completed",
                    "result": (
                        None if failure else f"Report for {inputs.get('client')}"
                    ),
                    **({"error": failure} if failure else {}),
                }
            ],
        }
        # The questions it will ask, the one it is asking, and the answers.
        run.update(asks=list(workflow.get("asks") or []), asking=None, answers=[])
        if workflow_id == "665f":
            run["steps"] += [
                # Failed, and its setting let the run carry on, after
                # trying three times.
                {
                    "index": 1,
                    "status": "continued",
                    "result": None,
                    "error": "Slack didn't answer",
                    "attempts": 3,
                },
                # Turned off: no result, only why.
                {"index": 2, "status": "skipped", "reason": "This step is turned off."},
            ]
        state.runs.insert(0, run)
        state.polls[run_id] = 0
        return run

    # ── creating and changing workflows ──

    def _may_write(self, state: StandIn) -> bool:
        if "workflows:write" in state.scopes:
            return True
        self._error(403, "API key lacks required scope(s)", error_code="missing_scope")
        return False

    @staticmethod
    def _validate(raw: bytes) -> tuple[int, Any]:
        try:
            body = _body(raw, ("program",))
            program = _program(body.get("program"))
        except _Refused as refused:
            return 400, {"error": str(refused)}
        error = _program_error(program)
        if error:
            return 200, {"valid": False, "error": error}
        steps = [
            {"index": index, "kind": statement["kind"]}
            for index, statement in enumerate(program["body"])
        ]
        report: dict[str, Any] = {
            "valid": True,
            "preview": {"steps": steps, "outputs": {}},
            "actions": _actions(program),
            "has_trigger": _starts_from_trigger(program),
            "steps": steps,
        }
        if not report["actions"] and not report["has_trigger"]:
            report["warnings"] = {
                "warning": "This workflow makes no api.request calls and has no "
                "trigger; if it is meant to perform actions or run automatically "
                "it is currently a no-op."
            }
        return 200, report

    def _create(self, state: StandIn, raw: bytes) -> tuple[int, Any]:
        try:
            body = _body(raw, ("name", "description", "program"))
            name = _name(body.get("name"), required=True)
            description = _description(body.get("description")) or ""
            program = _savable(_program(body.get("program")), previous=None)
        except _Refused as refused:
            return 400, refused.body
        workflow_id = f"w{state.next_workflow_id}"
        state.next_workflow_id += 1
        workflow: dict[str, Any] = {
            "id": workflow_id,
            "name": name,
            "description": description,
            "publish_state": "published",
            "created_by": "u1",
            "created_at": "2026-10-27T12:00:00+00:00",
            "updated_at": "2026-10-27T12:00:00+00:00",
            "last_run_at": None,
            "inputs": [],
            "outputs": [],
            "versions": 1,
        }
        _set_program(workflow, program)
        state.workflows[workflow_id] = workflow
        return 201, self._saved(state, workflow)

    def _change(
        self, state: StandIn, method: str, workflow_id: str, raw: bytes
    ) -> tuple[int, Any]:
        workflow = state.workflows.get(workflow_id)
        if workflow is None:
            return 404, {"error": "Workflow not found"}
        if workflow.get("view_only"):
            return 403, {
                "error": "You have view-only access to this workflow",
                "error_code": "item_view_only",
            }
        previous = workflow.get("program")
        try:
            if method == "PUT":
                body = _body(raw, ("name", "description", "program"))
                if all(body.get(f) is None for f in ("name", "description", "program")):
                    raise _Refused(
                        'Nothing to change: send a new "program", "name" or '
                        '"description".'
                    )
                program = previous
                if body.get("program") is not None:
                    program = _savable(_program(body["program"]), previous=previous)
            else:
                body = _body(raw, ("operations", "name", "description"))
                operations = body.get("operations")
                if not isinstance(operations, list) or not 1 <= len(operations) <= 100:
                    raise _Refused(
                        '"operations" must be a list of 1 to 100 JSON Patch '
                        "operations."
                    )
                patched = _patched(previous or _EMPTY_PROGRAM, operations)
                program = _savable(patched, previous=previous)
            name = _name(body.get("name"), required=False)
            description = _description(body.get("description"))
        except _Refused as refused:
            return 400, refused.body
        # The stand-in's key belongs to the member who turned the workflow
        # on, so a save keeps it listening, on the new version, as Lodol
        # does: trigger_paused is true only when a save turns it off.
        workflow["versions"] = workflow.get("versions", 1) + 1
        workflow["updated_at"] = "2026-10-27T12:30:00+00:00"
        if name is not None:
            workflow["name"] = name
        if description is not None:
            workflow["description"] = description
        if program is not None:
            _set_program(workflow, program)
        return 200, self._saved(state, workflow, trigger_paused=False)

    @staticmethod
    def _saved(
        state: StandIn, workflow: dict[str, Any], *, trigger_paused: bool | None = None
    ) -> dict[str, Any]:
        # As the server answers a save: the workflow as reading it gives it,
        # and what it needs.
        wanted = [path.split("/")[3] for path in _actions(workflow.get("program"))]
        payload = {
            **_shown(workflow, program=True),
            "version_id": _version_id(workflow),
            "url": f"https://app.lodol.com/create?programId={workflow['id']}",
            "apps_to_connect": [
                app.capitalize()
                for app in dict.fromkeys(wanted)
                if app not in state.connected_apps
            ],
        }
        if trigger_paused is not None:
            payload["trigger_paused"] = trigger_paused
        return payload

    def _stop(self, state: StandIn, run: dict[str, Any]) -> tuple[int, Any]:
        if run["status"] in ("success", "failed", "stopped"):
            return 400, {
                "error": f"Execution already {run['status']}",
                "error_code": "run_already_finished",
            }
        # A run on a step is asked to stop, and finishes that step first; one
        # not on a step (queued, or set aside) stops at once. Here, either
        # has stopped by the time it's next looked at.
        on_a_step = run["status"] == "running"
        run["status"] = "stopped"
        run["completed_at"] = "2026-10-13T09:00:05+00:00"
        self._withdraw(
            state,
            because="The run was stopped before anyone answered.",
            execution_id=run["execution_id"],
        )
        # The whole run, as reading it gives it.
        body = self._detail(run)
        if on_a_step:
            body.update(status="stopping", completed_at=None)
        return 200, body

    def _retry(
        self, state: StandIn, run: dict[str, Any], raw: bytes
    ) -> tuple[int, Any]:
        body = json.loads(raw) if raw.strip() else {}
        mode = body.get("from", "failed_step")
        if mode not in ("failed_step", "start"):
            return 400, {"error": '"from" must be "failed_step" or "start".'}
        offered = self._retry_options(run)
        if not offered["from_start"]:
            return 409, {
                "error": "Only a run that failed can be retried.",
                "error_code": "run_not_retryable",
            }
        if mode == "failed_step" and not offered["from_failed_step"]:
            return 409, {
                "error": "This run failed before Lodol kept where runs fail, so "
                "it can only be retried from the start.",
                "error_code": "run_not_retryable",
            }
        retry = self._new_run(
            state,
            run["workflow_id"],
            run["workflow_name"],
            run["inputs"],
            retry_of=run["execution_id"],
        )
        return 202, {
            "execution_id": retry["execution_id"],
            "retry_of": run["execution_id"],
            "workflow_id": retry["workflow_id"],
            "version_id": retry["version_id"],
            "workflow_name": retry["workflow_name"],
            "from": mode,
            "version": "latest",
            "url": _run_url(retry),
            "failed_step": (
                {"error_type": "step_failed", "retryable": True}
                if run["kept_where_it_failed"]
                else None
            ),
            "status": "queued",
        }

    @staticmethod
    def _retry_options(run: dict[str, Any]) -> dict[str, bool]:
        retryable = run["status"] == "failed" and not run["listening"]
        return {
            "from_start": retryable,
            "from_failed_step": retryable and run["kept_where_it_failed"],
        }

    @staticmethod
    def _advance(state: StandIn, run: dict[str, Any]) -> None:
        if run["status"] in ("success", "failed", "stopped") or run["listening"]:
            return
        state.polls[run["execution_id"]] = state.polls.get(run["execution_id"], 0) + 1
        if state.polls[run["execution_id"]] == 1:
            run["status"], run["started_at"] = "running", "2026-10-13T09:00:01+00:00"
        elif run["asking"] is not None:
            approval = next(a for a in state.approvals if a["id"] == run["asking"])
            if approval["status"] == "pending":
                return
            if run.pop("answer_seen", None) is None:
                # Answered, but the run reads awaiting_approval a moment
                # longer, until it has picked the answer up.
                run["answer_seen"] = True
                return
            run["answers"].append(approval["status"])
            run["status"], run["asking"] = "running", None
        elif run["asks"]:
            approval = {
                "id": f"a{state.next_approval_id}",
                "kind": "approval",
                "status": "pending",
                "title": run["asks"].pop(0),
                "execution_id": run["execution_id"],
                "workflow_id": run["workflow_id"],
                "workflow_name": run["workflow_name"],
            }
            state.next_approval_id += 1
            state.approvals.insert(0, approval)
            run["status"], run["asking"] = "awaiting_approval", approval["id"]
        else:
            run["status"] = "failed" if run["failure"] else "success"
            run["completed_at"] = "2026-10-13T09:00:04+00:00"
            if run["failure"]:
                run["error"] = run["failure"]
            elif run["workflow_id"] == "4e8d":
                run["outputs"] = {"paid": "rejected" not in run["answers"]}
            elif run["workflow_id"] in _OUTPUTS:
                run["outputs"] = dict(_OUTPUTS[run["workflow_id"]])

    @staticmethod
    def _filtered(
        runs: list[dict[str, Any]], query: dict[str, str], lists: dict[str, list[str]]
    ) -> list[dict[str, Any]]:
        # As the server reads them. It leaves out a status it doesn't know,
        # and with none left, doesn't filter by status at all.
        statuses = [
            status
            for status in (s.strip().lower() for s in lists.get("status", []))
            if status in _KNOWN_STATUSES
        ]
        if statuses:
            runs = [r for r in runs if r["status"] in statuses]
        start = _run_time(query.get("from"), "from")
        end = _run_time(query.get("to"), "to")
        if start is not None and end is not None and end <= start:
            raise ValueError("The end of the date range must be after its start.")
        if start is not None or end is not None:
            # By when a run started: one still queued hasn't.
            runs = [
                r
                for r in runs
                if r["started_at"] is not None
                and (start is None or _started(r) >= start)
                and (end is None or _started(r) < end)
            ]
        search = (query.get("search") or "").strip().lower()
        if search:
            runs = [
                r
                for r in runs
                if search
                in json.dumps(
                    [r["workflow_name"], r["inputs"], r["outputs"], r["error"]]
                ).lower()
            ]
        return runs

    @staticmethod
    def _listed(run: dict[str, Any]) -> dict[str, Any]:
        # As GET /executions lists a run: no outputs, no steps.
        fields = (
            "execution_id",
            "workflow_id",
            "version_id",
            "workflow_name",
            "status",
            "is_trigger_listener",
            "created_at",
            "started_at",
            "completed_at",
            "error",
        )
        return {**{name: run[name] for name in fields}, "url": _run_url(run)}

    def _detail(self, run: dict[str, Any]) -> dict[str, Any]:
        # As GET /executions/<id> gives a run: with what it handed back, and
        # how it can be retried.
        fields = (
            "execution_id",
            "workflow_id",
            "version_id",
            "workflow_name",
            "status",
            "is_trigger_listener",
            "created_at",
            "started_at",
            "completed_at",
            "error",
            "outputs",
            "retry_of",
        )
        return {
            **{name: run[name] for name in fields},
            "retry_options": self._retry_options(run),
            "url": _run_url(run),
        }

    @staticmethod
    def _reachable(state: StandIn, approval: dict[str, Any]) -> bool:
        return approval.get("workflow_id") not in state.hidden_workflows

    def _approval(self, state: StandIn, approval_id: str) -> dict[str, Any] | None:
        # A request the key can't see is one it can't read or answer either.
        approval = next((a for a in state.approvals if a["id"] == approval_id), None)
        if approval is None or not self._reachable(state, approval):
            return None
        return approval

    @staticmethod
    def _settled(approval: dict[str, Any]) -> dict[str, str]:
        # Why a request can't be answered any more, in the server's words.
        asks_for_reply = approval["kind"] == "reply"
        nobody = "Nobody replied to" if asks_for_reply else "Nobody decided"
        if approval["status"] == "cancelled":
            withdrawn = [
                event
                for event in approval.get("events") or []
                if event.get("type") == "cancelled"
            ]
            detail = withdrawn[-1].get("detail") if withdrawn else None
            return {
                "error": "This request was withdrawn."
                + (f" {detail}" if detail else ""),
                "error_code": "approval_withdrawn",
            }
        if approval["status"] == "expired":
            return {
                "error": f"{nobody} this request in time, so it has closed.",
                "error_code": "approval_expired",
            }
        if (approval.get("decision") or {}).get("via") == "timeout":
            return {
                "error": f"{nobody} this request in time, so it was "
                f"{approval['status']} automatically.",
                "error_code": "approval_expired",
            }
        answered = "answered" if asks_for_reply else "decided"
        return {
            "error": f"This request has already been {answered}.",
            "error_code": "approval_already_answered",
        }

    @staticmethod
    def _withdraw(state: StandIn, *, because: str, **matching: str) -> None:
        # As the server withdraws a run's pending requests when it stops.
        for approval in state.approvals:
            if approval["status"] == "pending" and all(
                approval.get(name) == value for name, value in matching.items()
            ):
                approval["status"] = "cancelled"
                approval.setdefault("events", []).append(
                    {"type": "cancelled", "detail": because}
                )

    def _decide(self, state: StandIn, approval_id: str, raw: bytes) -> tuple[int, Any]:
        approval = self._approval(state, approval_id)
        if approval is None:
            return 404, {"error": "Approval request not found."}
        data = json.loads(raw)
        if approval["status"] != "pending":
            return 409, self._settled(approval)
        if approval["kind"] == "reply":
            approval["status"] = "replied"
            approval["decision"] = {
                "decision": "replied",
                "reply": data.get("reply"),
                "decided_by": {"type": "api", "name": "API key 'e2e'"},
                "via": "api",
            }
        else:
            approval["status"] = data["decision"]
            approval["decision"] = {
                "decision": data["decision"],
                "comment": data.get("comment", ""),
                "decided_by": {"type": "api", "name": "API key 'e2e'"},
                "via": "api",
            }
        return 200, approval


# Every status the server keeps a run in, and so knows as a filter.
_KNOWN_STATUSES = frozenset(
    {
        "queued",
        "running",
        "success",
        "failed",
        "stopped",
        "paused",
        "awaiting_review",
        "awaiting_input",
        "awaiting_approval",
        "waiting",
        "waiting_for_trigger",
        "unknown",
    }
)


def _run_time(raw: str | None, name: str) -> dt.datetime | None:
    # As the server reads one: a date alone is the start of that day, and a
    # time without an offset is UTC.
    if raw is None or not raw.strip():
        return None
    text = raw.strip()
    if text[-1] in "Zz":
        text = text[:-1] + "+00:00"
    try:
        moment = dt.datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(
            f"{name} must be a date or time in ISO 8601, like 2026-10-15 or "
            "2026-10-15T09:30:00Z."
        ) from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return moment


def _shown(workflow: dict[str, Any], *, program: bool = False) -> dict[str, Any]:
    # A workflow as the workflow endpoints give it, without what only the
    # stand-in keeps (the questions its runs ask, its version count).
    shown = {
        "id": workflow["id"],
        "name": workflow["name"],
        "description": workflow.get("description", ""),
        "created_by": workflow.get("created_by"),
        "created_at": workflow.get("created_at"),
        "updated_at": workflow.get("updated_at"),
        "last_run_at": workflow.get("last_run_at"),
        "publish_state": workflow.get("publish_state", "published"),
        "starts_from_trigger": bool(workflow.get("starts_from_trigger")),
        "on": (
            bool(workflow.get("on")) if workflow.get("starts_from_trigger") else None
        ),
        "url": _workflow_url(workflow["id"]),
        "inputs": workflow["inputs"],
        "outputs": workflow["outputs"],
    }
    if program:
        shown["program"] = workflow.get("program") or {"kind": "Program"}
    return shown


def _version_id(workflow: dict[str, Any]) -> str:
    versions = workflow.get("versions", 1)
    return f"v{workflow['id']}" + (f".{versions}" if versions > 1 else "")


def _set_program(workflow: dict[str, Any], program: dict[str, Any]) -> None:
    workflow["program"] = program
    workflow["starts_from_trigger"] = _starts_from_trigger(program)
    workflow["version_id"] = _version_id(workflow)


class _Refused(Exception):
    """A request that can't be carried out as sent, and why."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.body = {"error": message, **({"error_code": code} if code else {})}


_EMPTY_PROGRAM: dict[str, Any] = {"kind": "Program", "version": 1, "body": []}

# The statements a program is made of, as the workflow guide lists them.
_STATEMENTS = frozenset(
    {
        "BlockStmt",
        "LetStmt",
        "AssignStmt",
        "IfStmt",
        "WhileStmt",
        "ForOfStmt",
        "RepeatStmt",
        "TryStmt",
        "WhenStmt",
        "FrequencyStmt",
        "BreakStmt",
        "ContinueStmt",
        "StopStmt",
        "ExprStmt",
    }
)


def _body(raw: bytes, allowed: tuple[str, ...]) -> dict[str, Any]:
    try:
        body = json.loads(raw) if raw.strip() else None
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise _Refused("The request body must be a JSON object.")
    unknown = sorted(name for name in body if name not in allowed)
    if unknown:
        raise _Refused(
            f"The request body has unknown field(s): {', '.join(unknown)}. It "
            f"takes {', '.join(allowed)}."
        )
    return body


def _program(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _Refused(
            '"program" must be the workflow\'s Program AST as a JSON object, '
            'such as {"kind": "Program", "version": 1, "body": [...]}.'
        )
    return value


def _name(value: Any, *, required: bool) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise _Refused('"name" must be the workflow\'s name, as text.')
    if len(value.strip()) > 255:
        raise _Refused(
            f'"name" is {len(value.strip()):,} characters; a workflow\'s name may '
            "be at most 255."
        )
    return value.strip()


def _description(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refused('"description" must be text.')
    if len(value) > 5000:
        raise _Refused(
            f'"description" is {len(value):,} characters; it may be at most 5,000.'
        )
    return value.strip()


def _program_error(program: dict[str, Any]) -> str | None:
    # What the stand-in holds a program to: the shape of one, made of
    # statements it knows.
    if program.get("kind") != "Program":
        return 'A program\'s "kind" must be "Program"'
    body = program.get("body")
    if not isinstance(body, list):
        return 'A program\'s "body" must be a list of statements'
    for index, statement in enumerate(body):
        if not isinstance(statement, dict) or statement.get("kind") not in _STATEMENTS:
            return f"Statement {index} of the program isn't a statement"
    return None


def _savable(program: dict[str, Any], *, previous: Any) -> dict[str, Any]:
    error = _program_error(program)
    if error:
        raise _Refused(
            f"The workflow is invalid and was not saved: {error}. "
            "POST /api/v1/workflows/validate checks a program without saving it.",
            code="invalid_workflow",
        )
    if isinstance(previous, dict) and previous.get("body") and not program["body"]:
        raise _Refused(
            "Refusing to replace this workflow's steps with an empty program. To "
            'change only its name or description, leave out "program".',
            code="invalid_workflow",
        )
    return program


def _nodes(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _nodes(item)
    elif isinstance(value, list):
        for item in value:
            yield from _nodes(item)


def _actions(program: Any) -> list[str]:
    # The action paths of its api.request calls.
    paths = []
    for node in _nodes(program):
        args = node.get("args")
        if node.get("kind") == "NativeCallExpr" and node.get("name") == "api.request":
            if isinstance(args, list) and len(args) > 1 and isinstance(args[1], dict):
                paths.append(str(args[1].get("value")))
    return paths


def _starts_from_trigger(program: Any) -> bool:
    # A trigger or schedule can only be its first statement.
    body = program.get("body") if isinstance(program, dict) else None
    if not isinstance(body, list) or not body or not isinstance(body[0], dict):
        return False
    first = body[0]
    if first.get("kind") in ("WhenStmt", "FrequencyStmt"):
        return True
    init = first.get("init")
    return (
        first.get("kind") == "LetStmt"
        and isinstance(init, dict)
        and init.get("kind") == "NativeCallExpr"
        and str(init.get("name", "")).endswith("_trigger")
    )


def _patched(program: dict[str, Any], operations: list[Any]) -> dict[str, Any]:
    # JSON Patch's replace, add and remove, in order, to a copy.
    patched = copy.deepcopy(program)
    for number, operation in enumerate(operations, start=1):
        try:
            _apply(patched, operation)
        except (KeyError, IndexError, ValueError, TypeError):
            raise _Refused(
                f"Couldn't apply the patch: operation {number} doesn't fit the "
                "workflow's program. The workflow is unchanged."
            ) from None
    return patched


def _apply(document: dict[str, Any], operation: Any) -> None:
    if not isinstance(operation, dict) or operation.get("op") not in (
        "replace",
        "add",
        "remove",
    ):
        raise ValueError(operation)
    path = operation.get("path")
    if not isinstance(path, str) or not path.startswith("/"):
        raise ValueError(path)
    *steps, last = [
        part.replace("~1", "/").replace("~0", "~") for part in path[1:].split("/")
    ]
    parent: Any = document
    for step in steps:
        parent = parent[int(step)] if isinstance(parent, list) else parent[step]
    op = operation["op"]
    if isinstance(parent, list):
        if op == "add":
            index = len(parent) if last == "-" else int(last)
            if not 0 <= index <= len(parent):
                raise IndexError(index)
            parent.insert(index, operation.get("value"))
        elif op == "remove":
            del parent[int(last)]
        else:
            parent[int(last)] = operation.get("value")
        return
    if not isinstance(parent, dict):
        raise TypeError(path)
    if op in ("replace", "remove") and last not in parent:
        raise KeyError(path)
    if op == "remove":
        del parent[last]
    else:
        parent[last] = operation.get("value")


def _started(run: dict[str, Any]) -> dt.datetime:
    started = _run_time(run["started_at"], "started_at")
    assert started is not None
    return started


# Why each workflow's runs fail, for those that do.
_FAILURES = {"7a1c": "Sheet not found", "5c3d": "The accounting system didn't answer"}
# What each workflow's runs hand back when they succeed.
_OUTPUTS: dict[str, dict[str, Any]] = {"665f": {"total": 1250}, "5c3d": {"synced": 12}}

_FALLBACK_CODES = {
    400: "invalid_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    422: "unprocessable_request",
    429: "rate_limited",
}


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.state = StandIn()


def serve(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    # Real sockets and real sleeps, but short ones.
    monkeypatch.setattr(constants, "INITIAL_POLL_INTERVAL", 0.01)
    monkeypatch.setattr(constants, "MAX_POLL_INTERVAL", 0.05)
    httpd = Server()
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def address(server: Server) -> str:
    return f"http://127.0.0.1:{server.server_address[1]}"


# ── The endpoints served by Lodol's AI tools, and connections ───────────
# Answered in the shapes the live server answers in (see the probes these
# were copied from): ids under ``workflow_id``, ``value_id`` and
# ``folder_id``, pages by offset with ``next_offset``.

_RESTORABLE_UNTIL = "2026-11-27T09:00:00+00:00"
_APP = "https://app.lodol.com"


def _workflow_url(workflow_id: str) -> str:
    return f"{_APP}/create?programId={workflow_id}"


def _run_url(run: dict[str, Any]) -> str:
    return f"{_APP}/runs/{run['workflow_id']}?executionId={run['execution_id']}"


def _folder_url(folder_id: str) -> str:
    return f"{_APP}/workflows?folderId={folder_id}"


def _new_id(state: StandIn, prefix: str) -> str:
    ident = f"{prefix}{state.next_thing}"
    state.next_thing += 1
    return ident


def _to_trash(state: StandIn, kind: str, thing: dict[str, Any]) -> None:
    state.trash.insert(
        0,
        {
            "type": kind,
            f"{kind}_id": thing.get("id") or thing.get("folder_id"),
            "name": thing["name"],
            "deleted_at": "2026-10-28T09:00:00+00:00",
            "deleted_by": "Ada Lovelace",
            "deleted_for_good_at": _RESTORABLE_UNTIL,
            "goes_back_to": "the top level",
            "restore_with": f"POST /api/v1/{kind}s/<{kind}_id>/restore",
            "thing": thing,
        },
    )


# The stand-in's catalog: two apps, an action each, one trigger.
_APPS: dict[str, dict[str, Any]] = {
    "stripe": {
        "id": "stripe",
        "name": "Stripe",
        "description": "Take payments.",
        "categories": ["Payments & Billing"],
        "connects": "with_credentials",
        "credentials": [
            {"id": "secretKey", "label": "API key", "required": True, "hint": ""}
        ],
    },
    "gmail": {
        "id": "gmail",
        "name": "Gmail",
        "description": "Send and read email.",
        "categories": ["Email"],
        "connects": "by_signing_in",
        "credentials": [],
        "connect_url": f"{_APP}/apps",
    },
}
_ACTIONS: dict[str, dict[str, Any]] = {
    "stripe_create_coupon": {
        "id": "stripe_create_coupon",
        "application": "Stripe",
        "app": "stripe",
        "method": "POST",
        "path": "/actions/library/stripe/create-coupon",
        "description": "Make a Stripe coupon.",
        "parameters": [
            {"name": "percent_off", "type": "number", "required": False},
            {"name": "duration", "type": "string", "required": False},
        ],
    },
    "gmail_send_email": {
        "id": "gmail_send_email",
        "application": "Gmail",
        "app": "gmail",
        "method": "POST",
        "path": "/actions/library/gmail/send-email",
        "description": "Send an email.",
        "parameters": [{"name": "to", "type": "string", "required": True}],
    },
}
_TRIGGERS: dict[str, dict[str, Any]] = {
    "stripe_new_payment_trigger": {
        "id": "stripe_new_payment_trigger",
        "display_name": "New payment",
        "description": "Runs when someone pays you in Stripe.",
        "params": [{"name": "status", "arg_index": 0, "required": False}],
        "output": {"amount": "The amount in cents."},
    }
}


def _search(items: dict[str, dict[str, Any]], query: dict[str, str]) -> Any:
    if not query.get("search"):
        return None
    words = query["search"].lower().split()
    limit = int(query.get("limit", 10))
    found = [
        item
        for item in items.values()
        if any(word in json.dumps(item).lower() for word in words)
    ]
    return found[:limit]


def _page(items: list[Any], query: dict[str, str], key: str) -> dict[str, Any]:
    offset = int(query.get("offset", 0))
    limit = int(query.get("limit", 100))
    page: dict[str, Any] = {key: items[offset : offset + limit]}
    page["next_offset"] = offset + limit if offset + limit < len(items) else None
    return page


def _shown_value(value: dict[str, Any], *, rows: bool) -> dict[str, Any]:
    shown = {k: v for k, v in value.items() if k != "rows"}
    if value["kind"] == "table":
        shown["row_count"] = len(value["rows"])
        if rows:
            shown["rows"] = [
                {"index": i, "row": row} for i, row in enumerate(value["rows"])
            ]
    elif not rows:
        shown["preview"] = json.dumps(shown.pop("value"))
    return shown


def _folder(folder: dict[str, Any]) -> dict[str, Any]:
    return {
        "folder_id": folder["folder_id"],
        "name": folder["name"],
        "path": folder["name"],
        "parent_folder_id": folder.get("parent_folder_id"),
        "url": _folder_url(folder["folder_id"]),
    }


def more_routes(  # pylint: disable=too-many-return-statements
    handler: Handler,
    state: StandIn,
    method: str,
    parts: list[str],
    query: dict[str, str],
    raw: bytes,
) -> bool:
    def answer(status: int, body: Any) -> bool:
        handler._reply(status, body)
        return True

    def write(work: Callable[[], tuple[int, Any]]) -> bool:
        handler._idempotent(state, raw, work)
        return True

    def body() -> dict[str, Any]:
        data = json.loads(raw) if raw.strip() else {}
        return data if isinstance(data, dict) else {}

    head = parts[:1]
    if parts == ["me"]:
        return answer(
            200,
            {
                "workspace": {"id": "5f0a", "name": "Acme", "handle": "acme"},
                "member": {
                    "id": "u1",
                    "name": "Ada Lovelace",
                    "email": "ada@acme.test",
                },
                "key": {
                    "name": "Reports",
                    "prefix": "sk_live_e2e",
                    "scopes": sorted(state.scopes),
                    "expires_at": None,
                },
            },
        )
    if parts == ["usage"]:
        return answer(
            200,
            {
                "runs": {
                    "used": len(state.runs),
                    "included_each_month": 1000,
                    "left": 1000 - len(state.runs),
                    "resets_at": "2026-11-01T00:00:00+00:00",
                }
            },
        )
    # ── workflows ──
    if head == ["workflows"] and len(parts) >= 3 and parts[2] != "run-async":
        return _workflow_routes(
            handler, state, method, parts, query, answer, write, body
        )
    # ── connections ──
    if head == ["connections"]:
        if "connections:read" not in state.scopes:
            handler._error(
                403, "API key lacks required scope(s)", error_code="missing_scope"
            )
            return True
        if method == "GET" and len(parts) == 1:
            found = [
                c for c in state.connections if c["app"] == query.get("app", c["app"])
            ]
            return answer(200, {"connections": found})
        conn = next(
            (c for c in state.connections if len(parts) > 1 and c["id"] == parts[1]),
            None,
        )
        if method == "POST" and len(parts) == 1:
            return write(lambda: _connect(state, body()))
        if conn is None:
            return answer(404, {"error": "Connection not found"})
        if method == "GET":
            return answer(200, conn)
        if method == "POST" and parts[2:] == ["test"]:
            conn["last_test"] = {
                "outcome": "working",
                "message": "",
                "tested_at": "2026-10-28T09:00:00+00:00",
            }
            return answer(200, conn)
        if method == "DELETE":

            def remove() -> tuple[int, Any]:
                state.connections.remove(conn)
                return 200, {"id": conn["id"], "app": conn["app"], "removed": True}

            return write(remove)
    # ── the catalog ──
    if head == ["apps"]:
        if len(parts) == 1:
            found = _search(_APPS, query)
            if found is None:
                return answer(400, {"error": '"query" is needed.'})
            return answer(
                200,
                {
                    "apps": [
                        {
                            "id": a["id"],
                            "display_name": a["name"],
                            "description": a["description"],
                            "categories": a["categories"],
                            "connected": any(
                                c["app"] == a["id"] for c in state.connections
                            ),
                        }
                        for a in found
                    ]
                },
            )
        app = _APPS.get(parts[1])
        if app is None:
            return answer(404, {"error": f"There's no app '{parts[1]}'."})
        if parts[2:] == ["actions"]:
            return answer(
                200,
                {
                    "app": app["id"],
                    "display_name": app["name"],
                    "actions": [
                        {
                            "id": a["id"],
                            "description": a["description"],
                            "parameters": [p["name"] for p in a["parameters"]],
                        }
                        for a in _ACTIONS.values()
                        if a["app"] == app["id"]
                    ],
                },
            )
        return answer(200, {k: v for k, v in app.items() if k != "categories"})
    for name, items in (("actions", _ACTIONS), ("triggers", _TRIGGERS)):
        if head == [name]:
            if len(parts) == 1:
                found = _search(items, query)
                if found is None:
                    return answer(400, {"error": '"query" is needed.'})
                return answer(200, {name: found})
            item = items.get(parts[1])
            if item is None:
                close = ", ".join(sorted(items)[:3])
                return answer(
                    404,
                    {
                        "error": f"No {name[:-1]} with id '{parts[1]}'. Did you mean {close}?"
                    },
                )
            return answer(200, item)
    # ── values ──
    if head == ["values"]:
        return _value_routes(handler, state, method, parts, query, answer, write, body)
    # ── folders and the Trash ──
    if head == ["folders"]:
        return _folder_routes(state, method, parts, query, answer, write, body)
    if parts == ["trash"]:
        trashed = [
            {k: v for k, v in item.items() if k != "thing"}
            for item in state.trash
            if item["type"] == query.get("kind", item["type"])
            and query.get("query", "").lower() in item["name"].lower()
        ]
        limit = int(query.get("limit", 50))
        return answer(200, {"items": trashed[:limit], "has_more": len(trashed) > limit})
    return False


def _connect(state: StandIn, data: dict[str, Any]) -> tuple[int, Any]:
    unknown = sorted(set(data) - {"app", "credentials", "name", "sharing"})
    if unknown:
        return 400, {"error": f"Unknown field: {', '.join(unknown)}."}
    app = _APPS.get(str(data.get("app")))
    if app is None:
        return 404, {"error": f"There's no app '{data.get('app')}'."}
    if app["connects"] == "by_signing_in":
        return 400, {
            "error": f"{app['name']} connects by signing in, which takes a browser. "
            f"Connect it on the Apps page: {_APP}/apps",
            "error_code": "connect_in_browser",
            "connect_url": f"{_APP}/apps",
        }
    credentials = data.get("credentials") or {}
    if not credentials.get("secretKey"):
        return 400, {"error": 'Stripe needs "secretKey" (API key) in "credentials".'}
    if not str(credentials["secretKey"]).startswith("sk_"):
        return 400, {
            "error": "Stripe didn't accept these credentials: Stripe rejected this "
            "key. Nothing was saved.",
            "error_code": "credentials_rejected",
        }
    conn = {
        "id": _new_id(state, "c"),
        "app": app["id"],
        "app_name": app["name"],
        "name": data.get("name") or app["name"],
        "status": "connected",
        "sharing": data.get("sharing") or "personal",
        "in_use": True,
        "connected_by_you": True,
        "last_test": None,
        "expires_at": None,
        "created_at": "2026-10-28T09:00:00+00:00",
        "updated_at": "2026-10-28T09:00:00+00:00",
    }
    state.connections.insert(0, conn)
    return 201, conn


def _workflow_routes(  # pylint: disable=too-many-return-statements
    handler: Handler,
    state: StandIn,
    method: str,
    parts: list[str],
    query: dict[str, str],
    answer: Callable[[int, Any], bool],
    write: Callable[[Callable[[], tuple[int, Any]]], bool],
    body: Callable[[], dict[str, Any]],
) -> bool:
    workflow_id, action = parts[1], parts[2:]
    if method == "POST" and action == ["restore"]:

        def restore() -> tuple[int, Any]:
            item = next(
                (t for t in state.trash if t.get("workflow_id") == workflow_id), None
            )
            if item is None:
                return 404, {
                    "error": f"No workflow with id '{workflow_id}' in this "
                    "workspace's Trash."
                }
            state.trash.remove(item)
            state.workflows[workflow_id] = item["thing"]
            return 200, {
                "workflow_id": workflow_id,
                "name": item["name"],
                "url": _workflow_url(workflow_id),
                "restored": True,
                "versions_restored": item["thing"].get("versions", 1),
                "trigger_on": False,
            }

        return write(restore)
    workflow = state.workflows.get(workflow_id)
    if workflow is None:
        return answer(404, {"error": "Workflow not found"})
    name = workflow["name"]
    about = {
        "workflow_id": workflow_id,
        "name": name,
        "url": _workflow_url(workflow_id),
    }
    starts_itself = bool(workflow.get("starts_from_trigger"))
    if method == "POST" and action == ["turn-off"]:
        if not starts_itself:
            return answer(
                400,
                {
                    "error": f"'{name}' runs when someone starts it, so it has no on "
                    "or off.",
                    "error_code": "workflow_not_runnable",
                },
            )

        def turn_off() -> tuple[int, Any]:
            was_on = bool(workflow.get("on"))
            workflow["on"] = False
            return 200, {
                "id": workflow_id,
                "name": name,
                "url": about["url"],
                "on": False,
                "was_on": was_on,
            }

        return write(turn_off)
    if method == "POST" and action == ["turn-on"]:

        def turn_on() -> tuple[int, Any]:
            if not starts_itself:
                return 400, {
                    "error": f"'{name}' runs when someone starts it, so it has no "
                    "on or off and there is nothing to turn on.",
                    "error_code": "workflow_not_runnable",
                }
            workflow["on"] = True
            return 200, {**about, "on": True, "starts": {"type": "app_trigger"}}

        return write(turn_on)
    if method == "POST" and action == ["duplicate"]:

        def duplicate() -> tuple[int, Any]:
            copy_id = _new_id(state, "w")
            copied = {
                **copy.deepcopy(workflow),
                "id": copy_id,
                "name": body().get("name") or f"{name} (copy)",
                "on": False,
                "versions": 1,
            }
            state.workflows[copy_id] = copied
            return 201, {
                "workflow_id": copy_id,
                "name": copied["name"],
                "url": _workflow_url(copy_id),
                "folder_id": workflow.get("folder_id"),
                "copied_from": {"workflow_id": workflow_id, "name": name},
                "apps_to_connect": [],
                "created": True,
            }

        return write(duplicate)
    versions = workflow.get("versions", 1)
    if method == "GET" and action == ["versions"]:
        listed = [
            {
                "version_id": f"v{workflow_id}" + (f".{n}" if n > 1 else ""),
                "version": n,
                "current": n == versions,
                "saved_at": "2026-10-27T12:00:00+00:00",
                "saved_by": "Ada Lovelace",
                "workflow_name": name,
            }
            for n in range(versions, 0, -1)
        ]
        return answer(
            200, {**about, **_page(listed, query, "versions"), "total": versions}
        )
    if method == "POST" and action[:1] == ["versions"] and action[2:] == ["restore"]:
        version_id = action[1]
        known = {
            f"v{workflow_id}" + (f".{n}" if n > 1 else ""): n
            for n in range(1, versions + 1)
        }
        if version_id not in known:
            return answer(
                404,
                {"error": f"Workflow '{name}' has no version with id '{version_id}'."},
            )
        if known[version_id] == versions:
            return answer(
                400,
                {
                    "error": f"That is the version '{name}' is at now, so nothing changed."
                },
            )

        def restore_version() -> tuple[int, Any]:
            workflow["versions"] = versions + 1
            return 200, {
                **about,
                "version_id": f"v{workflow_id}.{versions + 1}",
                "version": versions + 1,
                "restored_from_version": known[version_id],
                "on": bool(workflow.get("on")),
            }

        return write(restore_version)
    if method == "GET" and action == ["next-runs"]:
        if not starts_itself:
            return answer(
                400,
                {
                    "error": f"'{name}' doesn't run on a schedule: it runs when someone starts it."
                },
            )
        count = int(query.get("count", 3))
        return answer(
            200,
            {
                **about,
                "on": bool(workflow.get("on")),
                "schedules": [
                    {
                        "repeats": "every 1 hours",
                        "timezone": "UTC",
                        "runs": [
                            {
                                "at": f"2026-10-28T{10 + n:02d}:00:00+00:00",
                                "when": "...",
                            }
                            for n in range(count)
                        ],
                    }
                ],
            },
        )
    if action == ["settings"]:
        settings = workflow.setdefault(
            "settings",
            {
                "tell_person_it_runs_as": True,
                "also_tell": [],
                "turn_off_after_failures": 25,
            },
        )

        def shown() -> dict[str, Any]:
            return {
                **about,
                **settings,
                "also_tell": [
                    {"name": e.split("@")[0], "email": e} for e in settings["also_tell"]
                ],
                "can_change": True,
            }

        if method == "GET":
            return answer(200, shown())

        def change() -> tuple[int, Any]:
            data = body()
            if not data:
                return 400, {"error": "Give at least one setting to change."}
            for email in data.get("also_tell") or []:
                if not email.endswith("@acme.test"):
                    return 400, {"error": f"{email} is not a member of this workspace."}
            settings.update(data)
            return 200, shown()

        return write(change)
    del handler
    return False


def _value_routes(  # pylint: disable=too-many-return-statements
    handler: Handler,
    state: StandIn,
    method: str,
    parts: list[str],
    query: dict[str, str],
    answer: Callable[[int, Any], bool],
    write: Callable[[Callable[[], tuple[int, Any]]], bool],
    body: Callable[[], dict[str, Any]],
) -> bool:
    if "values:read" not in state.scopes:
        handler._error(
            403, "API key lacks required scope(s)", error_code="missing_scope"
        )
        return True
    if len(parts) == 1:
        if method == "GET":
            found = sorted(
                (
                    v
                    for v in state.values.values()
                    if query.get("query", "") in v["name"]
                ),
                key=lambda v: v["name"],
            )
            return answer(
                200,
                _page([_shown_value(v, rows=False) for v in found], query, "values"),
            )

        def create() -> tuple[int, Any]:
            data = body()
            if any(v["name"] == data.get("name") for v in state.values.values()):
                return 400, {"error": f"There's already a Value named {data['name']}."}
            value_id = _new_id(state, "6a")
            value: dict[str, Any] = {
                "value_id": value_id,
                "name": data["name"],
                "applies_to": data["applies_to"],
                "workflows_can_change": data.get("workflows_can_change", False),
            }
            if data.get("workflow_ids"):
                value["workflows"] = [
                    {"workflow_id": w, "name": w} for w in data["workflow_ids"]
                ]
            if "columns" in data:
                value.update(kind="table", columns=data["columns"], rows=[])
            else:
                kind = type(data["value"]).__name__
                value.update(
                    kind={"str": "text", "int": "number"}.get(kind, kind),
                    value=data["value"],
                )
            state.values[value_id] = value
            return 201, _shown_value(
                value, rows=False if value["kind"] == "table" else True
            )

        return write(create)
    value = state.values.get(parts[1])
    if value is None:
        return answer(404, {"error": f"No Value with id '{parts[1]}'."})
    if method == "GET":
        shown = _shown_value(value, rows=True)
        if value["kind"] == "table":
            first = int(query.get("row_offset", 0))
            limit = int(query.get("row_limit", 100))
            shown["rows"] = shown["rows"][first : first + limit]
            if first + limit < len(value["rows"]):
                shown["next_row_offset"] = first + limit
        return answer(200, shown)
    if method == "PATCH":

        def update() -> tuple[int, Any]:
            data = body()
            if "value" in data:
                value["value"] = data["value"]
            if "applies_to" in data:
                value["applies_to"] = data["applies_to"]
                value["workflows"] = [
                    {"workflow_id": w, "name": w}
                    for w in data.get("workflow_ids") or []
                ]
            if "workflows_can_change" in data:
                value["workflows_can_change"] = data["workflows_can_change"]
            return 200, _shown_value(value, rows=True)

        return write(update)
    rows: Any = value.get("rows")
    summary = {"value_id": value["value_id"], "name": value["name"]}
    if parts[2:] == ["rows"] and method == "POST":

        def add() -> tuple[int, Any]:
            added = body()["rows"]
            rows.extend(added)
            for row in added:
                value["columns"] += [c for c in row if c not in value["columns"]]
            return 201, {
                **summary,
                "row_count": len(rows),
                "columns": value["columns"],
                "added": len(added),
            }

        return write(add)
    index = int(parts[3])

    def change() -> tuple[int, Any]:
        data = body()
        if index >= len(rows) or rows[index] != data.get("current"):
            return 409, {
                "error": "That row has changed since you read it, so it was left as "
                "it is. Read the table again.",
                "error_code": "row_changed",
            }
        if method == "PUT":
            rows[index] = data["row"]
        else:
            del rows[index]
        return 200, {**summary, "row_count": len(rows), "columns": value["columns"]}

    return write(change)


def _folder_routes(  # pylint: disable=too-many-return-statements
    state: StandIn,
    method: str,
    parts: list[str],
    query: dict[str, str],
    answer: Callable[[int, Any], bool],
    write: Callable[[Callable[[], tuple[int, Any]]], bool],
    body: Callable[[], dict[str, Any]],
) -> bool:
    if parts == ["folders"] and method == "GET":
        found = sorted(
            (
                f
                for f in state.folders.values()
                if query.get("query", "").lower() in f["name"].lower()
            ),
            key=lambda f: f["name"],
        )
        listed = [
            {
                **_folder(f),
                "workflows": sum(
                    w.get("folder_id") == f["folder_id"]
                    for w in state.workflows.values()
                ),
            }
            for f in found
        ]
        return answer(200, {**_page(listed, query, "folders"), "total": len(listed)})
    if parts == ["folders"] and method == "POST":

        def create() -> tuple[int, Any]:
            data = body()
            folder_id = _new_id(state, "f")
            state.folders[folder_id] = {
                "folder_id": folder_id,
                "name": data["name"],
                "parent_folder_id": data.get("parent_folder_id"),
            }
            return 201, {**_folder(state.folders[folder_id]), "created": True}

        return write(create)
    if parts == ["folders", "move"]:

        def move() -> tuple[int, Any]:
            data = body()
            moved = []
            for item in data["items"]:
                things = (
                    state.workflows if item["type"] == "workflow" else state.folders
                )
                thing = things[item["id"]]
                thing[
                    "folder_id" if item["type"] == "workflow" else "parent_folder_id"
                ] = data["folder_id"]
                moved.append(
                    {"type": item["type"], "id": item["id"], "name": thing["name"]}
                )
            target = state.folders.get(data["folder_id"] or "")
            return 200, {"moved": moved, "folder": _folder(target) if target else None}

        return write(move)
    folder_id = parts[1]
    if parts[2:] == ["restore"]:

        def restore() -> tuple[int, Any]:
            item = next(
                (t for t in state.trash if t.get("folder_id") == folder_id), None
            )
            if item is None:
                return 404, {
                    "error": f"No folder with id '{folder_id}' in this workspace's Trash."
                }
            state.trash.remove(item)
            state.folders[folder_id] = item["thing"]
            return 200, {**_folder(item["thing"]), "restored": True}

        return write(restore)
    folder = state.folders.get(folder_id)
    if folder is None:
        return answer(
            404, {"error": f"No folder with id '{folder_id}' in this workspace."}
        )
    if method == "GET":
        return answer(
            200,
            {
                "folder": {**_folder(folder), "access": "edit"},
                "subfolders": [
                    {"folder_id": f["folder_id"], "name": f["name"]}
                    for f in state.folders.values()
                    if f.get("parent_folder_id") == folder_id
                ],
                "workflows": [
                    {
                        "workflow_id": w["id"],
                        "name": w["name"],
                        "url": _workflow_url(w["id"]),
                    }
                    for w in state.workflows.values()
                    if w.get("folder_id") == folder_id
                ],
                "documents": [],
                "websites": [],
            },
        )
    if method == "PATCH":

        def rename() -> tuple[int, Any]:
            folder["name"] = body()["name"]
            return 200, _folder(folder)

        return write(rename)

    def delete() -> tuple[int, Any]:
        del state.folders[folder_id]
        _to_trash(state, "folder", folder)
        return 200, {
            "folder_id": folder_id,
            "name": folder["name"],
            "deleted": True,
            "in_trash": True,
            "restorable_until": _RESTORABLE_UNTIL,
        }

    return write(delete)
