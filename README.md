# Lodol for Python

Run your Lodol workflows from Python: start runs, wait for them, follow their history, and answer the approvals they ask for. Turn workflows on and off, connect apps, keep Values and tables, and organise folders.

```bash
pip install lodol
```

Python 3.10 or later.

## Quickstart

Create an API key in Lodol under **Settings > API Keys**, then:

```bash
export LODOL_API_KEY="sk_live_..."
```

```python
from lodol import Lodol

lodol = Lodol()

run = lodol.workflows.run("665f...", inputs={"client": "Acme"}, wait=True)
print(run.outputs)  # {"total": 1250}
```

That starts the workflow, waits for it to finish, and gives you what it handed back: `run.outputs` holds each output the workflow declares, by name. If the run fails or is stopped, it raises `RunFailedError` instead, so a script never carries on as if it worked.

Make one `Lodol()` and reuse it. It keeps connections open between calls and can be shared between threads.

## Run a workflow

```python
workflow = lodol.workflows.get("665f...")

for workflow_input in workflow.inputs:
    print(workflow_input.name, workflow_input.type, workflow_input.required)
for output in workflow.outputs:
    print(output.name, output.type)  # what run.outputs will hold

run = lodol.workflows.run(workflow, inputs={"client": "Acme", "month": "2026-05"})
print(run.id, run.status)  # "683b...", "queued"
```

Without `wait=True`, `run` returns as soon as the run is queued. A run started while the workspace already has as many going as its plan allows comes back `queued` too, and starts when one of them finishes. A workflow's `id` stays the same when it's edited, so it's safe to store.

**Inputs** are given by name and converted to each input's type, so `"21"` reaches a number input as `21`, and an optional input you leave out takes its default. Dates, times and `Decimal`s are sent as text Lodol reads (`date(2026, 5, 1)` becomes `"2026-05-01"`). An input the workflow doesn't declare, a missing required one, or a value of the wrong type raises `BadRequestError` naming the input, and nothing runs.

**Running something exactly once.** A retried request never starts a second run. To make sure a run happens once even across separate attempts, such as a nightly job that may be restarted, pass the same `idempotency_key` each time:

```python
lodol.workflows.run(
    "665f...",
    inputs={"client": "Acme", "month": "2026-05"},
    idempotency_key="monthly-report:acme:2026-05",
)
```

Within 24 hours, the same key with the same inputs returns the run it already started, even if the first attempt is still under way. The same key with different inputs raises `UnprocessableEntityError`. Any text works as a key, up to 256 characters as it is sent: a character other than printable ASCII is sent percent-encoded, which takes up to 12 characters, so a key with accents can be shorter.

**Workflows that start themselves.** A workflow that starts from its own trigger or schedule, which `workflow.starts_from_trigger` says, doesn't run to an end: running it sets it listening, and each event it catches starts a run of its own, which `runs.list` lists. The listening run has `run.is_trigger_listener` set, and its status reads `"running"` for as long as it listens. Waiting on it, with `wait=True` or `runs.wait`, returns it at once, with a warning, since there's no end to wait for.

## Wait for a run

```python
from lodol import RunFailedError, WaitTimeoutError

try:
    run = lodol.runs.wait("683b...", timeout=600)
except RunFailedError as error:
    print("It didn't work:", error.run.error)
except WaitTimeoutError:
    print("Still going after 10 minutes. It carries on in Lodol.")
else:
    print(run.outputs)
    for step in run.steps or []:
        print(step.index, step.status, step.result)
```

`wait` checks on the run often at first, then less often, at most every 10 seconds, and never faster than your plan's API allowance (the Free plan's 5 requests a minute means a check every 12 seconds). Rate limits and brief outages don't end a wait: it slows down and keeps going, and gives up only when `timeout` passes, or after five minutes without a successful check.

The finished run comes with its outputs (`run.outputs`) and its step results (`run.steps`). An output the run never set is `None`. `RunFailedError` carries the run too, as `error.run`, so you can see which step failed. If the run has finished but its step results can't be fetched in time, you get the run without them rather than an error. Without a `timeout`, `wait` waits as long as the run takes, including while it waits for someone to answer an approval.

Each step's `status` is one of `StepStatus`: `"completed"`, `"failed"`, `"continued"` (it failed, but its setting let the run carry on; `step.error` says what went wrong) or `"skipped"` (it's turned off, so it has no result, and `step.reason` says so). A step that retried says how many tries it took in `step.attempts`.

## Retry a failed run

```python
from lodol import RunFailedError

try:
    run = lodol.workflows.run("5c3d...", wait=True)
except RunFailedError as error:
    print(error.run.error)  # "The accounting system didn't answer"
    # Once it's back, pick up at the step that failed:
    run = lodol.runs.retry(error.run, wait=True)

print(run.outputs)  # {"synced": 12}
```

A retry is a new run, with the data the failed one started with (its inputs, or the event its trigger caught), and its `retry_of` is the failed run's `id`. By default it picks up at the step that failed, without running the steps before it again, so what they did (an email sent, a row added) isn't done twice. If the workflow has been edited since, the retry runs it as it is now when the steps before the one that failed are unchanged, so a fix to that step is picked up. `from_start=True` runs the whole workflow again instead. `wait`, `timeout` and `idempotency_key` work as they do for `workflows.run`.

`runs.get(run).retry_options` says which retries a failed run offers. A run that didn't fail can't be retried, nor can one a run calling its workflow started (retry that run instead), and one that failed before Lodol kept where runs fail can only be retried from the start. Asking for a retry a run doesn't offer raises `ConflictError` with `code` `"run_not_retryable"`.

## Follow runs

```python
for run in lodol.runs.list(workflow="665f...", limit=20):
    print(run.created_at, run.status)
```

Runs come newest first. Loop over the result and pages are fetched as you go, so stopping early costs nothing extra. Leave out `limit` to go through all of them, and `workflow` to see every workflow's runs. Listed runs leave out `outputs` and `steps`; `runs.get` has them. A failed run says why in `run.error`, listed or not.

```python
from datetime import date

for run in lodol.runs.list(status="failed", started_from=date(2026, 10, 1)):
    print(run.started_at, run.workflow_name, run.error)
```

`status` takes one status or several (`status=["failed", "stopped"]`). `started_from` and `started_to` bound when runs started, `started_to` itself left out: a `date` is the start of that day, UTC, and a `datetime` without a timezone is taken as UTC. `search` finds runs by their workflow's name or a value in their data, such as a client's name in their inputs. A status runs can't be listed by, such as a typo, raises `ValueError` before anything is sent, rather than quietly listing every run.

```python
run = lodol.runs.get("683b...", include_steps=True)
lodol.runs.stop(run)
```

`run.workflow_id` is the workflow's `id`. `run.version_id` is the version of the workflow that ran, which changes as the workflow is edited. Times are timezone-aware `datetime`s.

Stopping a run doesn't undo the steps it already finished. `stop` returns the run, as `runs.get` would, with status `"stopping"` while it finishes the step it's on, or `"stopped"`. If the run had already finished, `stop` returns it as it finished rather than raising.

```python
run = lodol.runs.get("683b...")
lodol.runs.stop(run)
lodol.runs.delete(run)
```

Deleting a run removes it from the history, as deleting it in Lodol does, along with the runs it started: its trigger's, or the workflows it called. It can't be undone: `delete` returns a `Deleted` whose `restorable_until` is `None`. A run still going has to be stopped first, or deleting it raises `ConflictError` with `code` `"run_not_finished"`. It needs a key with the **Delete runs** scope, which isn't ticked by default, made by a member who's allowed to delete runs. Like every delete, a retry never deletes twice.

## Answer approvals

A workflow's **Ask a person** step (**Request approval** in older workflows) pauses its run until someone answers. Your own system can answer instead of a person in Lodol:

```python
run = lodol.workflows.run("4e8d...")

approval = lodol.approvals.wait_for(run)  # until the run asks
if approval is not None:
    print(approval.title)  # "Pay invoice #4471?"
    lodol.approvals.approve(approval, comment="Matches the purchase order")

run = lodol.runs.wait(run)
print(run.outputs)  # {"paid": True}
```

`wait_for` waits until the run asks for an answer and returns the request it's waiting on, or `None` if the run succeeds without asking. It paces itself as `runs.wait` does, raises `RunFailedError` if the run fails or is stopped first, and takes a `timeout` too. A run can ask more than once: call `wait_for` again after each answer. A workflow that starts from its own trigger never asks itself, since the runs its events start do, so `wait_for` returns `None` for it at once, with a warning.

To answer whatever is waiting, from any run:

```python
for approval in lodol.approvals.list():  # pending ones, newest first
    print(approval.title, approval.details, approval.workflow_name)

    if approval.type == "approval":
        lodol.approvals.approve(approval, comment="Matches the purchase order")
        # or lodol.approvals.reject(approval, comment="Wrong amount")
    elif approval.buttons:
        # Some requests need a written answer alongside the button.
        reply = "Done" if approval.written_answer == "required" else None
        lodol.approvals.answer(approval, approval.buttons[0], reply=reply)
    else:
        lodol.approvals.reply(approval, "The PO number is 4471")
```

A request with buttons of its own (`approval.buttons`, such as `("Post it", "Skip")` or just `("Submit",)`) is answered by pressing one with `answer`. `approval.written_answer` says whether it takes writing alongside (`"none"`, `"optional"` or `"required"`), sent as `reply=`, and a request that carries text to check (`approval.draft`) takes it back changed as `draft=`:

```python
for approval in lodol.approvals.list():
    if "Post it" in approval.buttons:
        lodol.approvals.answer(
            approval,
            "Post it",
            reply="Ship it Friday",
            draft=approval.draft.replace("[3]", "41"),
        )
```

The run reads the button pressed as `answer`. An approval's buttons are `"Approve"` and `"Reject"`, so `answer` works on one too.

The run carries on as soon as it's answered. An answer sent with an API key is recorded as that key's. `approvals.list(status="all")` includes answered requests, with `approval.decision` saying who answered, when and how, and the button pressed (`decision.answer`). `approvals.list(run=...)` lists one run's requests, and `workflow=` one workflow's.

A request that's no longer pending can't be answered: you get `ConflictError`, whose `code` says what happened to it. `"approval_already_answered"`: someone answered it first. `"approval_expired"`: nobody answered in time, so it closed, or the step's time limit decided it automatically. `"approval_withdrawn"`: the run was stopped, or its workflow deleted, before anyone answered.

## Workflows

```python
workflows = lodol.workflows.list()
drafts = [workflow for workflow in workflows if workflow.is_draft]

deleted = lodol.workflows.delete("665f...")
restored = lodol.workflows.restore(deleted)  # back from the Trash
```

`workflows.list()` gives every workflow the key's member can see, by name (or those whose name matches `search=`), without its steps; loop over it and pages are fetched as you go, as with runs. `workflow.url` is where to open a workflow in Lodol, `workflow.folder_id` the folder it's in, and `workflow.created_by` who made it (a `Person`, with `id` and `name`).

Deleting moves the workflow, with every version of it, to the Trash, as deleting it in Lodol does: runs in progress stop, and its trigger or schedule stops listening. Its past runs stay readable. `delete` returns a `Deleted`, with the workflow's `id` and `restorable_until`: `workflows.restore` brings it back, with the same `id`, until then, 30 days on, and returns it; after that it's gone for good. Restoring one that isn't in the Trash raises `NotFoundError`. Both need a key with the **Delete workflows** scope, which isn't ticked by default, made by a member who's allowed to delete workflows.

A delete is never made twice: a retried request gets back the first one's answer.

```python
copy = lodol.workflows.duplicate("665f...", name="Monthly report for Globex")
lodol.workflows.run(copy, inputs={"client": "Globex"})
```

`duplicate` makes a new workflow, in the same folder, with its own `id`: named `name`, or the original's with "(copy)", and returns it. A copy of a workflow that starts itself is off until it's turned on.

### Turn workflows on and off

```python
listener = lodol.workflows.get("9b2e...")
print(listener.starts_from_trigger, listener.on)  # True, False

listener = lodol.workflows.turn_on(listener)
print(listener.on)  # True
for time in lodol.workflows.next_runs(listener, count=3):
    print(time)

listener = lodol.workflows.turn_off(listener)
```

`workflow.on` says whether a workflow that starts from its own trigger or schedule is on: listening, so each event it catches, or each time its schedule comes round, starts a run of its own. It's `None` for one that runs only when started. `turn_on` turns one on without running it (running it turns it on too), and returns the workflow as it now is, as `turn_off` does, and is refused with `BadRequestError` saying what's missing when an app it uses isn't connected or a setting is blank. `turn_off` stops it listening; a run it already started finishes. Either raises `BadRequestError` with `code` `"workflow_not_runnable"` for a workflow that runs only when started. `next_runs` says when a scheduled workflow runs next, as a list of `datetime`s, soonest first (`count=` up to 10 for each schedule); for one that's off, they're the times it would run if turned on now. Turning on and off needs the **Run workflows** scope (`workflows:execute`).

### Versions

```python
for version in lodol.workflows.versions("665f...", limit=5):
    print(version.number, version.name, version.saved_at, version.current)
```

Every save makes a version, newest first, with who saved it (`saved_by`, a `Person`); `version.name` is what a person called it, if anyone did, and `named_only=True` keeps only those. `workflows.restore_version(workflow, version)` makes an earlier one current, saved as a new version, so the one it replaces stays in the history; it returns the workflow, whose `version_id` names the new version. A workflow that was on stays on, running the restored version, unless the restored version's trigger can't start: then it's turned off.

### When a workflow fails

```python
settings = lodol.workflows.settings("665f...")
print(settings.also_tell, settings.turn_off_after_failures)

lodol.workflows.update_settings(
    "665f...",
    also_tell=["kim@acme.test"],
    turn_off_after_failures=5,
)
```

`also_tell` lists the other members told when a run fails, by email, and replaces the whole list when given (`[]` for nobody else); an address that isn't a member's raises `BadRequestError`. `tell_person_it_runs_as` says whether the person a failing run ran as hears. `turn_off_after_failures` turns a workflow that starts itself off after its trigger or schedule starts that many failed runs in a row; `0` is never.

## Create and change workflows

```python
program = {
    "kind": "Program",
    "version": 1,
    "body": [
        {
            "kind": "ExprStmt",
            "expr": {
                "kind": "DisplayBuiltIn",
                "value": {"kind": "Literal", "value": "Hello from Lodol"},
            },
        }
    ],
}

check = lodol.workflows.validate(program)  # saves nothing
if not check.valid:
    raise ValueError(check.error)

workflow = lodol.workflows.create("Say hello", program, description="A first workflow")
print(workflow.url)  # where to open it in Lodol

workflow = lodol.workflows.edit(
    workflow,
    [{"op": "replace", "path": "/body/0/expr/value/value", "value": "Hello again"}],
)
workflow = lodol.workflows.update(workflow, name="Say hello again")
```

A workflow's steps are its `program`, the same structure `workflows.get(...).program` gives you. `validate` checks one without saving it: `check.error` says what to fix, and for a valid program, `check.warnings` names likely mistakes. It checks the program, not what the key's member may use (connections, and the workflows it calls), so a program that passes can still be refused when saved. `create` saves a new workflow, published, and private to the key's member until they share it in Lodol. It doesn't run it. A program Lodol can't save raises `BadRequestError` with `code` `"invalid_workflow"`, and nothing is saved.

`update` replaces a workflow's `program`, `name` or `description`, leaving the rest as it is, and `edit` changes its program with JSON Patch operations (`"replace"`, `"add"` or `"remove"`), applied in order to the program as it is now. Each is saved as an edit in Lodol is: as a new version, or, when the workflow was saved within the last few minutes, over that version; `workflow.version_id` names the version saved. A workflow that's on stays on, listening with the new version, when the member who made the key turned it on, or when only its name or description changes. A save that turns it off, such as another member's change to its steps, sets `workflow.trigger_paused`: run it again to set it listening on the new version. After any save, `workflow.apps_to_connect` names the apps it uses that the key's member has yet to connect in Lodol, which it can't run without.

These need a key with the **Create and edit workflows** scope (`workflows:write`), which is ticked by default, made by a member allowed to create or edit workflows. A save is never made twice: a retried request gets back the workflow the first one saved.

## Connect apps

```python
stripe = lodol.apps.get("stripe")
print(stripe.connects)  # "with_credentials"
for credential in stripe.credentials or []:
    print(credential.id, credential.label, credential.required)  # secretKey API key True

connection = lodol.connections.create(
    "stripe", {"secretKey": "sk_live_..."}, name="Live key", sharing="workspace"
)
print(connection.status)  # "connected"
```

`apps.get` says how an app connects. One that takes credentials (`"with_credentials"`) lists them by `id`, and `connections.create` takes them the same way. Lodol asks the app whether it accepts them before saving anything: if it doesn't, you get `BadRequestError` with `code` `"credentials_rejected"`, and nothing is saved. An app you connect by signing in (`"by_signing_in"`) needs a browser, so `connections.create` raises `ConnectInBrowserError`, a kind of `BadRequestError` with `code` `"connect_in_browser"`, whose `connect_url` is where a person connects it in Lodol (as is `app.connect_url`).

`sharing` is `"personal"`, so only your own runs use it, or `"workspace"`, so everyone's do (sharing with particular roles is set in Lodol). A personal connection takes the **Run workflows** permission to add or remove, and one shared with the workspace **Manage apps**. `create` always adds a new connection, never replaces one.

```python
slack = list(lodol.connections.list(app="slack"))
for connection in slack:
    print(connection.name, connection.status, connection.sharing, connection.in_use)

tested = lodol.connections.test(slack[0])
print(tested.last_test.outcome if tested.last_test else None)  # "working"
lodol.connections.delete(tested)
```

`list` gives the connections the key's member may use, newest first, fetched a page at a time as you loop; `connection.in_use` marks the one their runs use for its app, and `connection.connected_by` says who connected it. `status` is `"connected"`, `"needs_sign_in"` or `"failing"`. `test` asks the app whether it still accepts a connection, and only reads; `last_test.outcome` is `"working"`, `"failed"` or `"unknown"` (the app has no safe way to test). Deleting a connection can't be undone (it returns a `Deleted` whose `restorable_until` is `None`): a workflow listening through it is turned off, and steps that used it stop working rather than act as another account. Connections are never returned with their credentials.

These need a key with the **See connected apps** (`connections:read`) or **Connect and remove apps** (`connections:write`) scope, which aren't ticked by default.

## Find apps, actions and triggers

```python
for app in lodol.apps.search("accounting"):
    print(app.id, app.name, app.connected)

for action in lodol.apps.actions("stripe"):
    print(action.id, action.description)

action = lodol.actions.get("stripe_create_coupon")
print(action.path)  # "/actions/library/stripe/create-coupon", as a workflow names it
for parameter in action.parameters or []:
    print(parameter.name, parameter.type, parameter.required)

trigger = lodol.triggers.search("new Stripe payment")[0]
print(trigger.id, lodol.triggers.get(trigger).outputs)
```

The catalog is what workflows are built from. `search` takes plain words (an app's name, what it does, a category) and returns the best matches first, up to `limit` (10, at most 25). A search, and `apps.actions` and `apps.triggers` (all of an app's), give a summary of each; `actions.get` and `triggers.get` give one in full: an action's `path` (how a workflow's program names it), its `parameters` (as `Parameter`s, with anything more, such as options, in `parameter.raw`) and what it returns (`returns`, a JSON schema), a trigger's `parameters` and what each event it catches holds (`outputs`). An id with nothing behind it raises `NotFoundError`, whose message suggests the closest. Any key may look.

## Values

Values are what workflows keep between runs, which they read as `@values.NAME`: a single value, or a table of rows.

```python
count = lodol.values.create("invoices_sent", 0, workflows_can_change=True)
lodol.values.set(count, 41)

prices = lodol.values.create("prices", columns=["item", "price"])
lodol.values.add_rows(prices, [{"item": "tea", "price": 4}, {"item": "cake", "price": 6}])

for row in lodol.values.rows(prices):
    if row.data["item"] == "cake":
        lodol.values.replace_row(prices, row, {"item": "cake", "price": 7})
```

`create` takes a value (text, a number, true or false, a list or a dict), or `columns` alone to start an empty table. A name is letters, numbers and underscores, not starting with a number, and can't be changed. By default every workflow can read a Value; `workflows=[...]` limits it to those, and `workflows_can_change=True` lets running workflows change it, such as a counter they add to. `values.update` changes either later, and `values.set` replaces what it holds.

`values.list()` lists them by name, each with its `type` (`"table"`, or the single value's: `"text"`, `"number"`, `"boolean"`, `"list"` or `"object"`, or `None` for one that holds nothing) and a table's `columns` and `row_count`. A list shortens what it shows: up to 12 columns, each name cut to 40 characters, and up to 5 of the workflows a Value is for. `values.get` gives every column, and up to 50 of the workflows (those the key's member can see), so read a Value with it before building rows from its `columns`, and don't build a `values.update` from `workflow_ids` for a Value chosen for more than 50 workflows: the ones left out would lose it. `values.get` also adds a single value's `value`, and `values.rows` loops over a table's rows, each a `TableRow` with its `index` and its cells (`data`). Secrets aren't listed: they're set in Lodol. `values.delete` deletes one for good; it needs a key with the **Delete values** scope (`values:delete`), which isn't ticked by default.

`replace_row` and `remove_row` take a row as `rows` gave it: if someone (or a workflow) has changed or removed it since, it's left alone and you get `ConflictError` with `code` `"row_changed"`, so read the table again. `replace_row` returns the row as it now is. Removing a row moves the ones after it up. These need a key with the **values:write** scope.

## Folders and the Trash

```python
clients = lodol.folders.create("Clients")
acme = lodol.folders.create("Acme", parent=clients)
lodol.folders.move(acme, workflows=["665f..."])

for workflow in lodol.folders.get(acme).workflows or []:
    print(workflow.name)  # "Monthly report"

deleted = lodol.folders.delete(acme)
for item in lodol.trash.list():
    print(item.type, item.name, item.restorable_until, item.restores_to)
lodol.folders.restore(deleted)
```

`folders.list()` lists the folders by path, each folder followed by its subfolders, each with how many workflows and folders it holds (`workflow_count`, `folder_count`); `folders.get`, and the calls that make, rename or restore one, say what's in it (`folders` and `workflows`). `move(to, workflows=..., folders=..., documents=..., websites=...)` moves them into a folder, or out of their folders to the top level with `to=None`. Deleting a folder moves it, with everything in it, to the Trash; `folders.restore` brings it all back where it was within 30 days. `trash.list()` lists what's there, most recently deleted first (`type="workflow"`, `"folder"`, `"document"` or `"website"` for one kind), and `workflows.restore` and `folders.restore` take an item from it; documents and websites are restored in Lodol. Reading folders needs the **List workflows** scope, changing them **Create and edit workflows**, and deleting, restoring and the Trash **Delete workflows**.

## Your key and your plan

```python
me = lodol.me()
print(me.workspace_name, me.member_email, me.scopes)

usage = lodol.usage()
print(usage.used, usage.limit, usage.remaining)  # 40 1000 960
```

`me()` says which workspace a key is for, the member it acts for, and its scopes, which is the first thing to check when a call is refused. Any key may ask. `usage()` gives this month's runs: how many are `used`, how many the plan includes (`limit`), how many `remaining`, and when they come back (`resets_at`); the last three are `None` on a plan that doesn't limit runs.

## Errors

When Lodol or the network says no, the SDK raises a `LodolError`. Errors from the API carry Lodol's own explanation as their message, and `code`, a stable name for what went wrong (such as `"run_already_finished"`): decide what to do from `code`, since the wording may change. `request_id` names the request; it's also in the error's text, so quote that when you contact Lodol's support. A call that can't be made as written (inputs that aren't a dict, a timeout that isn't a number) raises `TypeError` or `ValueError` before anything is sent.

| Exception | When | What to do |
| --- | --- | --- |
| `RunFailedError` | A run you waited for failed or was stopped | Look at `error.run` |
| `WaitTimeoutError` | A run wasn't finished within `timeout` | Wait again, or stop it. The run carries on |
| `BadRequestError` | The request was refused, such as inputs that don't fit, or credentials an app rejected (`code` `"credentials_rejected"`) | Read the message: it names the problem |
| `ConnectInBrowserError` | A `BadRequestError` for an app that connects by signing in | Send a person to `error.connect_url` |
| `AuthenticationError` | The key is missing, wrong, revoked or expired | Check `LODOL_API_KEY` |
| `PermissionDeniedError` | The key's scopes, or its creator's role, don't allow this | Give the key the scope, or use another key |
| `NotFoundError` | No such workflow, run, approval, connection, Value or folder in this workspace (or one the key's member can't see), or nothing in the Trash to restore | Check the id |
| `ConflictError` | An approval was already answered, expired or was withdrawn (`code` says which); a table row changed since you read it (`"row_changed"`); or Lodol was still working on an earlier attempt of a request after five minutes | For an approval, nothing. Otherwise check before trying again: the message has the key to retry with |
| `RunLimitError` | This month's runs are used up | Runs come back at `error.resets_at` |
| `RateLimitError` | Too many requests, for longer than the SDK waits on its own | Wait `error.retry_after` seconds |
| `APIConnectionError`, `APITimeoutError` | Lodol couldn't be reached, didn't answer, or had a certificate that couldn't be verified | Try again later; for a certificate, see the message |

## What happens automatically

- **Retries.** A request that fails for a passing reason (a dropped connection, a server error, a rate limit that clears within a minute) is sent again, up to `max_retries` times, with growing pauses. Only requests that can't take effect twice are retried: reads, checking a workflow and testing a connection; every write, since each carries an idempotency key; and anything a rate limit refused, since Lodol refuses before doing anything. A `request()` without an `idempotency_key` that fails otherwise, and limits that last longer, are reported at once.
- **Idempotency keys.** Every write Lodol takes one on gets one: runs, run retries, stops, approval answers, workflow saves, copies, restores and settings, turning a workflow on or off, connecting and removing apps, Values and their rows, folders, and every delete. So a retry can never start a second run, answer twice, save twice or add a row twice. If a retry finds Lodol still working on the first attempt, it waits for that, up to five minutes, rather than starting again.
- **Timeouts.** Each request may take 30 seconds (`timeout`). Waiting for a run has its own `timeout`.
- **Security.** Your key is only sent over HTTPS, except to Lodol Local on your own machine, which is reached directly, never through a proxy. It never appears in logs or reprs.

## Async

```python
from lodol import AsyncLodol

async with AsyncLodol() as lodol:
    run = await lodol.workflows.run("665f...", inputs={"client": "Acme"}, wait=True)

    async for approval in lodol.approvals.list():
        print(approval.title)
```

`AsyncLodol` does everything `Lodol` does, with every call awaited and lists looped over with `async for`. It works with asyncio and trio.

## Lodol Local

Point the client at your own installation:

```python
from lodol import Lodol

lodol = Lodol(base_url="http://localhost:3901")
```

or set `LODOL_BASE_URL`. Plain `http://` is allowed only for this machine (`localhost`, or `host.docker.internal` from a container); anything else must be `https://`.

## Settings

| Argument | Environment variable | Default |
| --- | --- | --- |
| `api_key` | `LODOL_API_KEY` | (required) |
| `base_url` | `LODOL_BASE_URL` | `https://api-prod.lodol.com/api/v1` |
| `timeout` | | `30` seconds per request |
| `max_retries` | | `2` |
| `http_client` | | Your own `httpx2.Client` (or `httpx2.AsyncClient`) for proxies, custom certificates or tests |

Proxies and custom certificates are also picked up from the usual environment variables (`HTTPS_PROXY`, `SSL_CERT_FILE`).

## Logging

Set `LODOL_LOG=info` to see retries and what runs you're waiting for are doing, or `LODOL_LOG=debug` to see every request too. Or configure the `lodol` logger with Python's `logging`. Requests are logged by method, path and status only, never with your key or the inputs you send.

## Testing your code

Give the client an `httpx2` mock transport and answer as Lodol would:

```python
import httpx2
from lodol import Lodol


def fake_lodol(request: httpx2.Request) -> httpx2.Response:
    if request.url.path.endswith("/run"):
        return httpx2.Response(202, json={"id": "683b", "status": "queued"})
    return httpx2.Response(404, json={"error": "Workflow not found"})


lodol = Lodol(
    api_key="sk_live_test",
    http_client=httpx2.Client(transport=httpx2.MockTransport(fake_lodol)),
)
```

Models are plain data, so you can also build them directly: `Run(id="683b", status="success")`. They can be compared, hashed and pickled, and so can the SDK's errors.

## Endpoints the SDK doesn't cover yet

```python
body = lodol.request("GET", "/approvals", params={"status": "all"})
```

`request` reaches any Developer API endpoint and returns its JSON. Errors raise as they do everywhere else. A write is retried only when you give it an `idempotency_key`.

## Upgrading from 0.2

The next release follows Lodol's developer API as it now names things everywhere, and needs Lodol as of December 2026. `workflows.list()` pages, like every list; a delete returns `Deleted`; `approval.kind` is `approval.type`; and `workflow.created_by` is a `Person`. See [CHANGELOG.md](CHANGELOG.md) for the full list.

## Upgrading from 0.1

0.2 renames executions to runs, to match Lodol, and changes a few behaviors. See [CHANGELOG.md](CHANGELOG.md) for the full list.
