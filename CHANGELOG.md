# Changelog

## Unreleased

### New

- **Requests with buttons of their own.** Lodol's Ask a person step (Request approval, before) can offer any buttons, such as a single Submit or Post it and Skip, with a written answer that's optional, required or left out, and text the person can change before they answer. `approvals.answer(approval, button, reply=..., draft=...)` presses one. `Approval.buttons`, `written_answer`, `draft` and `timeout_answer` say how a request is answered, and `Decision.answer` and `Decision.draft` how it was. An approval's buttons are `"Approve"` and `"Reject"`, so `answer` works on it too; `approve`, `reject` and `reply` work as before, and point to `answer` when given a request with buttons of its own. Needs Lodol with LodolAI/lodol#5701; against an older Lodol, a request reads with the buttons its kind has.
- **Connecting apps.** `lodol.connections` lists the apps a key's member may use (`list(app=...)`), looks one up, connects an app that takes a key or other credentials (`create(app, credentials, name=..., sharing=...)`), asks the app whether it still accepts one (`test`) and removes one (`delete`), as `Connection`s, never with their credentials; `connection.connected_by` says who connected it. `apps.get(app)` says how an app connects and which credentials it takes. Credentials an app refuses raise `BadRequestError` with `code` `"credentials_rejected"`, and an app connected by signing in raises `ConnectInBrowserError`, a kind of `BadRequestError` (`code` `"connect_in_browser"`) whose `connect_url` says where a person connects it; either way nothing is saved. They need a key with the new **See connected apps** or **Connect and remove apps** scope.
- **Turning workflows on and off.** `workflows.turn_on(workflow)` turns on one that starts from its own trigger or schedule without running it, and `turn_off` turns it off; each returns the workflow as it now is. `Workflow.on` says whether it is on (`None` for one that runs only when started), and `workflows.next_runs` when a scheduled one runs next, as `datetime`s.
- **The Trash.** `workflows.delete` now moves a workflow to the Trash, as Lodol does, and `workflows.restore` brings it back, with the same `id`, until `Deleted.restorable_until`, 30 days on. `lodol.trash.list(type=..., search=...)` lists what's there, as `TrashItem`s.
- **Copies, versions and settings.** `workflows.duplicate` returns the copy, `workflows.versions` lists `WorkflowVersion`s, newest first, and `workflows.restore_version` makes one current and returns the workflow. `workflows.settings` and `update_settings` say and change who hears when a workflow fails and when it turns itself off.
- **Values.** `lodol.values` lists, reads, creates, changes (`set`, `update`) and deletes (`delete`, with the new **Delete values** scope) what workflows keep between runs, and a table's rows: `rows` lists them as `TableRow`s, and `add_rows`, `replace_row` and `remove_row` change them, leaving a row someone changed since it was read alone (`ConflictError`, `code` `"row_changed"`).
- **Folders.** `lodol.folders` lists, reads, creates, renames, moves into and out of, deletes and restores folders.
- **The catalog.** `lodol.apps`, `lodol.actions` and `lodol.triggers` search what workflows are built from and look one up in full, with its `Parameter`s and, for an action, the `path` a workflow names it by; `apps.actions(app)` and `apps.triggers(app)` list all of an app's.
- **`lodol.me()`** says which workspace a key is for, whom it acts for and its scopes, and **`lodol.usage()`** this month's runs against the plan's limit.
- `Workflow.url` now comes with every workflow, not only a saved one, with `folder_id` and `created_by`; and `Run.url` says where to see a run in Lodol.
- **One way to page.** Every list (workflows, runs, approval requests, connections, Values and their rows, folders, versions, the Trash) is a `Paginator` that fetches a page at a time as you loop, with `limit=` to stop early; the searches return their best matches as a list.

### Changed

Lodol's developer API now names things the same way everywhere, and the SDK follows it. It needs Lodol as of December 2026: runs are at `/runs`, started with `POST /workflows/:id/run`, and every list pages with a cursor. Update an older Lodol Local before upgrading.

- **`workflows.list()` returns a `Paginator`**, not a list, now that Lodol pages workflows, and takes `search=` to find workflows by name. Looping over it, or `list(...)` around it, works as before; indexing it doesn't.
- **A delete returns `Deleted`**, with the `id` of what it removed and `restorable_until` (`None` for what can't be restored, such as a run). It replaces `DeletedWorkflow`, whose `name` is gone, and `DeletedRun`, whose `started_runs_deleted` Lodol no longer reports.
- **`Approval.kind` is `Approval.type`**, as Lodol names it; its values are unchanged.
- **`Workflow.created_by` is a `Person`** (`id` and `name`), not the member's id as text.

### Upgrading from 0.2

| 0.2 | Now |
| --- | --- |
| `workflows = lodol.workflows.list()`, then `workflows[0]` | `list(lodol.workflows.list())[0]`, or loop over it |
| `DeletedWorkflow`, `deleted.name` | `Deleted`; get the name before deleting |
| `DeletedRun`, `deleted.started_runs_deleted` | `Deleted` |
| `approval.kind` | `approval.type` |
| `workflow.created_by` (an id) | `workflow.created_by.id` (and `.name`), or `None` |
| A mock answering `/run-async` with `{"execution_id": ...}` | `/run`, with `{"id": ...}`; runs are listed at `/runs` as `{"runs": [...], "next_cursor": ...}` |

### Fixed

- **`lodol.request` never sends a Python repr as a query value.** A generator or a dict's keys went out as `<generator object …>` or `dict_keys([...])`, and `bytes` as `b'…'`; on `/runs` Lodol ignores a status it can't read and listed every run. Any collection now repeats the parameter, as a list does, an enum is sent by its value, and `bytes` raise `TypeError`.
- **`LODOL_LOG` writes each line once** in an app that sets up logging of its own (`logging.basicConfig`, Django, uvicorn), not once from each handler.
- **`folders.move` takes documents and websites as `FolderItem`s**, as an earlier `folders.move` returned them, as it takes workflows. (`folders.get` lists a folder's workflows and folders, not its documents or websites.)
- **`values.create(name, columns=[])` raises `ValueError`** before anything is sent, rather than Lodol's general validation error.
- The README no longer says `values.get` gives a Value's workflows in full: it names up to 50, so a `values.update` built from `workflow_ids` would drop the rest. Nor that any key up to 256 characters works: the limit counts a key as it is sent, percent-encoded.
- **A list never skips items.** A page holding more than was asked for was cut to size, but the next page started after the whole of it, so the items past the cut were never given. They are now, and `limit=` still stops at its number.
- **An id of `.` or `..` stays an id.** Sent as it was, it was read as part of the address, so `connections.test("..")` reached `/test` and `folders.get(".")` the list of folders. It is now encoded, and Lodol answers that there is no such thing.
- **`folders.move(workflows=...)` takes the workflows a folder lists**, the `FolderItem`s that `folders.get` and `folders.move` return, as `folders=` already took its folders.
- **`lodol.request` leaves out a `None` in a list of query values**, as it does a parameter that is `None`, rather than sending the text `None`. A dict, set or list inside a list raises `TypeError` instead of going out as its Python repr.
- **NaN and infinity are refused before anything is sent.** An input, Value or row holding `float("nan")` or `float("inf")` went out as `NaN` or `Infinity`, which isn't JSON. `workflows.run` now raises `TypeError` naming the input, as for any other value that can't be sent, and nothing runs.
- **A retry waiting on an earlier attempt can't ask forever.** When Lodol answered that it was still working on the first attempt with a `Retry-After` of 0, or a date already past, the client asked again at once, without end, since its five-minute limit added up only the pauses. It now pauses at least half a second between asks, and gives up after five minutes as documented.
- **A wait's `timeout` of `nan` is refused**, as the client's already was. No deadline ever passed it, so `runs.wait`, `approvals.wait_for` and `wait=True` waited forever.
- **A pickled error no longer carries the API key.** An API error kept the HTTP response, whose request held the `Authorization` header, so a task queue that stores a failed task's exception stored the key. A pickled error's `response` now comes without its request; its status, headers and body are kept.
- **`workflows.next_runs` is soonest first** when a workflow's schedules are in different time zones. Lodol sorted the times as text, so `09:00-05:00` came before `13:00+00:00`.
- **A Value that holds nothing has `type` `None`**, as documented, not `"null"`.
- **The Trash's documents and websites.** `trash.list(type="document")` and `type="website"` work, and `folders.move` takes `documents=` and `websites=`. `workflows.restore` and `folders.restore`, given one, say it's restored in Lodol, not to call a `lodol.websites` that doesn't exist.
- **Lodol Local over HTTPS on your own machine** is reached directly, never through a proxy from the environment, as over HTTP.
- **A closed client says so** with a `LodolError`, not httpx's `RuntimeError`, and a `timeout` of `nan` is refused.
- **A wait with `timeout=0` looks at the run.** `workflows.run(..., wait=True, timeout=0)`, `runs.retry(..., wait=True, timeout=0)` and `runs.wait(run, timeout=0)` given a `Run` raised `WaitTimeoutError` ("it couldn't be checked") without asking Lodol, where `runs.wait(run_id, timeout=0)` checked once. They now all check once.
- **A timed-out check says how long it had.** `APITimeoutError` named the client's `timeout`, not the shorter one a wait gives its checks near the deadline.
- **Lodol Local over HTTPS trusts `SSL_CERT_FILE` and `SSL_CERT_DIR`.** Reaching it directly, not through the environment's proxies, also stopped the SDK reading the environment's certificates, so one with a certificate of its own (mkcert, say) couldn't be reached however they were set.
- **A key with a line break, space or curly quote in it is refused** with `ConfigurationError`, without repeating it. Sent as it was, httpx failed with the whole `Authorization` header, key and all, in the error's text, or with a `UnicodeEncodeError` that isn't a `LodolError`.
- **`lodol.request` keeps a query written in the path** when given `params` too. httpx replaced one with the other, so `request("GET", "/runs?status=failed", params={"limit": 5})` listed every run. A parameter named in both is `params`'.
- **A `timeout` of infinity is refused** with `ConfigurationError`. The client took it, and every request then raised `OverflowError`.
- **A very large `max_retries` can't overflow the pause between tries**, which raised `OverflowError` after about a thousand of them.
- **A wait isn't held up by an allowance used up long before.** A wait started after a request that used up the plan's requests for the minute paused for all of that minute, however long ago the request was, as Lodol had counted it then. It now pauses only for what's left of it.
- **`values.create(name, None)` makes a Value that holds nothing**, rather than raising `ValueError` as if no value were given.
- **`workflows.next_runs(count=...)` above 10 raises `ValueError`** before anything is sent, as Lodol gives at most 10 times for each schedule. Its documentation now says that for a workflow that's off, they're the times it would run if turned on.
- **A row removed since it was read raises `ConflictError` with `code` `"row_changed"`** from `values.replace_row` and `remove_row`, as one changed since does, rather than `BadRequestError`. Lodol now says so; an older Lodol Local still answers `BadRequestError`.
- **`approvals.answer` matches a button as Lodol does**, ignoring case and spacing, so `"Post  it"` is no longer refused before it's sent for a request whose button is `"Post it"`.
- **`request()` sends dates and times as ISO 8601** in `params`, as the SDK does everywhere else, not with the space `str()` puts in a `datetime`.
- **A `base_url` written `HTTP://…`** is reached directly, never through a proxy from the environment, as `http://` is.
- **Deletes are retried.** Lodol now takes an idempotency key on every delete, so `workflows.delete` and `runs.delete` carry one, as the new deletes do, and are sent again after passing trouble like any other write, never deleting twice. They were never retried before.
- **Two different `idempotency_key`s could name the same request.** A key with characters a header can't carry is sent percent-encoded, so `"é"` went as `%C3%A9`, the same as the key `"%C3%A9"` itself: the second call returned the first's run, or raised `UnprocessableEntityError`. A key that already reads like percent-encoding is now encoded too. Other keys are sent as before.
- **An `idempotency_key` with a space at either end can be sent.** It failed with `APIConnectionError` ("Couldn't reach Lodol"), as a header can't begin or end with a space; those spaces are now encoded.
- **`approvals.wait_for` looks for the request when it finds the run asking at its deadline.** With `timeout=0`, or when the check that found the run `awaiting_approval` came at the deadline, it raised `WaitTimeoutError` without looking for the request the run was waiting on.
- **A run's id in capitals works in `approvals.wait_for` and `approvals.list(run=...)`.** Lodol found the run's requests, but the SDK then left them all out, so `wait_for` never returned one.

- **`trigger_paused` says whether the save turned the workflow off.** A workflow that's on stays on through a save by the member who turned it on, or one that only renames it, but Lodol answered `trigger_paused=True` for any workflow that was on. It now answers `True` only when the save turned it off, once Lodol has LodolAI/lodol#4995. The SDK passes the value through unchanged.

## 0.2.0 (2026-10-29)

The SDK, redesigned for production use, and its first release on PyPI. 0.1 was only ever installable from GitHub; if you used it, see [Upgrading from 0.1](#upgrading-from-01).

### New

- **Outputs.** `run.outputs` holds what a run handed back, by the names its workflow declares, and `workflow.outputs` lists them, so a script reads results instead of digging through step results.
- **`AsyncLodol`**: everything `Lodol` does, for asyncio and trio.
- **Approvals.** `lodol.approvals` lists the approval requests runs are waiting on, and answers them with `approve`, `reject` or `reply`. `approvals.wait_for(run)` waits until a run asks, pacing itself as `runs.wait` does, and returns the request it's waiting on, and `approvals.list(run=..., workflow=...)` lists one run's or one workflow's. Answering one that's no longer pending raises `ConflictError` with a `code` saying why: `"approval_already_answered"`, `"approval_expired"` or `"approval_withdrawn"`.
- **Deleting runs.** `runs.delete(run)` removes a finished run, and the runs it started, from the history. It needs a key with the new **Delete runs** scope.
- **Retrying a failed run.** `runs.retry(run)` runs it again with the data it started with, picking up at the step that failed without running the steps before it again, or, with `from_start=True`, from the top. `run.retry_options` says which retries a run offers, and a retry's `run.retry_of` names the run it retried.
- **Creating and changing workflows.** `workflows.create` saves a new one, `update` replaces a workflow's steps, name or description, and `edit` changes its steps with JSON Patch operations; `workflows.validate` checks a program without saving it, as a `WorkflowCheck`. A save says where to open the workflow (`url`), the version it saved (`version_id`), the apps still to connect (`apps_to_connect`) and whether it paused a listening trigger (`trigger_paused`). They need a key with the **Create and edit workflows** scope, which is ticked by default.
- **Lists you just loop over.** `runs.list()` and `approvals.list()` fetch pages as you go, newest first; `limit=` stops early.
- **Finding runs.** `runs.list()` narrows to runs in a status or several (`status=`), that started in a time range (`started_from=`, `started_to=`), or whose workflow's name or data matches (`search=`). A status runs can't be listed by raises `ValueError` before anything is sent, since Lodol would ignore it and list every run.
- **Lodol Local**, and any other address: `base_url=` or `LODOL_BASE_URL`.
- **`RunFailedError`.** Waiting for a run that fails or is stopped raises, with the finished run attached, so a script never carries on as if it worked.
- **`RunLimitError`**, a kind of `RateLimitError`, so "this month's runs are used up" (with `resets_at`) can be told apart from "slow down".
- Every `APIStatusError` carries the server's machine-readable `code`, which the SDK itself now goes by, never the wording, and `request_id`, which is also in the error's text, so it comes along when an error is pasted into a support request.
- `Workflow.is_draft`. Times are timezone-aware `datetime`s, step results are `Step` objects, which say why a step was skipped (`reason`) and how many tries it took (`attempts`), and `RunStatus`, `StepStatus` and `ApprovalStatus` list the statuses. A step that failed but was let carry on is `"continued"`, and never taken for the step that failed a run.
- Dates, times, `Decimal`s and UUIDs in `inputs` are sent as text Lodol reads, and an input that can't be sent is named before anything is sent.
- Any text works as an `idempotency_key`, and the same inputs are always sent byte for byte the same way, so a key always recognizes its request.
- A workflow that starts from its own trigger, run with `wait=True` or waited on with `runs.wait`, returns at once with a warning, naming the workflow: its run is it listening, and never ends. `run.is_trigger_listener` says so, since its status reads `"running"` the whole time, and `workflow.starts_from_trigger` says so before it runs. A failed run says why in `run.error` in `runs.list` too.
- Models can be hashed, and errors can be pickled, so both cross process boundaries (multiprocessing, task queues).
- `LODOL_LOG=info` or `LODOL_LOG=debug` turns on logging.

0.2 needs Lodol as of October 2026, which sends the error codes, outputs, `is_trigger_listener`, `starts_from_trigger`, `retry_options` and `request_id` the SDK relies on, retries runs, filters runs by status, start time and search, lists one run's or one workflow's approval requests, says why one can't be answered, and creates and changes workflows. Update an older Lodol Local before upgrading.

### Fixed

- **A workspace that had used up its month's runs made `workflows.run` sleep until they came back, for up to a month.** The client waited out whatever `Retry-After` the server sent. It now raises `RunLimitError` at once, and never waits out a `Retry-After` longer than 60 seconds by itself.
- **A run retried after a timeout could raise `ConflictError` although it had started.** When the first attempt was still starting the run, the retry was refused as "in progress". The client now waits for that attempt, as the server asks, for up to five minutes, and returns its run.
- **Waiting for a run could end in `RateLimitError`.** It checked every 2 seconds and fetched every step's results each time: 30 requests a minute, six times the Free plan's allowance. It now checks often at first, then every 10 seconds, never faster than the workspace's allowance, and fetches step results once, at the end. It rides out rate limits and brief outages, keeps to its `timeout`, and never turns a finished run into an error because its step results couldn't be fetched.
- Retries back off with jitter, so clients that failed together don't all retry together. A request a rate limit refused is retried whatever it was, since Lodol refuses before doing anything; a certificate that can't be verified fails at once, with a hint.
- Lodol Local is reached directly, never through a proxy from the environment, which would have seen the key in plain HTTP.
- An error from a proxy no longer makes its HTML page the error message; the page stays on `error.body`.
- Printing a `Workflow` no longer prints its whole program.

### Upgrading from 0.1

| 0.1 | 0.2 |
| --- | --- |
| `client.executions` | `client.runs` |
| `Execution`, `execution.execution_id` | `Run`, `run.id` |
| `retrieve(...)` (and its alias `get(...)`) | `get(...)` |
| `include_step_results=` | `include_steps=` |
| `executions.list(workflow_id=..., limit=..., after=...)`, one page | `runs.list(workflow=..., limit=...)`, every page as you loop |
| `workflow.run()`, `workflow.delete()`, `execution.wait()`, `.refresh()`, `.stop()` | `lodol.workflows.run(workflow)`, `lodol.workflows.delete(workflow)`, `lodol.runs.wait(run)`, `lodol.runs.get(run)`, `lodol.runs.stop(run)`. Every method takes an id or the object |
| `wait()` returns a failed or stopped run | It raises `RunFailedError`; the run is `error.run` |
| `wait(poll_interval=...)` | Gone: waiting paces itself |
| `LodolTimeoutError` | `WaitTimeoutError`, which is also a `TimeoutError` |
| `RateLimitError.retry_after` as text | Seconds, as a number |
| `Lodol(session=requests.Session())` | `Lodol(http_client=httpx2.Client(...))` |
| `default_headers=`, `with_options()` | Removed; use `http_client` |
| Timestamps as text | Timezone-aware `datetime`s |
| `DeletedWorkflow.deleted` | Removed: it was always true |
| `executions.stop(idempotency_key=...)` | Removed: every stop gets its own key |
| Python 3.9 | Python 3.10 or later (3.9 reached end of life in October 2025) |
| Built on `requests` | Built on `httpx2` and `anyio` |

Importing `Execution` or `LodolTimeoutError` still works in 0.2, with a `DeprecationWarning`.

### Behind the scenes

- CI tests every supported Python (3.10 to 3.15), the oldest dependency versions the package allows, both async event loops, and every example in the README, which runs as written against a stand-in API that answers as the server's own code does.
- The source distribution includes the tests whole, so they run from it.
- The tests are type-checked, as users' code would be, and the package is built and checked as PyPI checks it on every change.
- The action that publishes to PyPI is pinned to a commit.
