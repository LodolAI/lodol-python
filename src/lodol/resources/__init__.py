"""What the client can work with: ``workflows``, ``runs``, ``approvals``,
``connections``, ``values``, ``folders``, the ``trash``, and the catalog
(``apps``, ``actions`` and ``triggers``)."""

from __future__ import annotations

from lodol.resources.approvals import Approvals, AsyncApprovals
from lodol.resources.catalog import (
    Actions,
    Apps,
    AsyncActions,
    AsyncApps,
    AsyncTriggers,
    Triggers,
)
from lodol.resources.connections import AsyncConnections, Connections
from lodol.resources.folders import AsyncFolders, Folders
from lodol.resources.runs import AsyncRuns, Runs
from lodol.resources.trash import AsyncTrash, Trash
from lodol.resources.values import AsyncValues, Values
from lodol.resources.workflows import AsyncWorkflows, Workflows

__all__ = [
    "Actions",
    "Approvals",
    "Apps",
    "AsyncActions",
    "AsyncApprovals",
    "AsyncApps",
    "AsyncConnections",
    "AsyncFolders",
    "AsyncRuns",
    "AsyncTrash",
    "AsyncTriggers",
    "AsyncValues",
    "AsyncWorkflows",
    "Connections",
    "Folders",
    "Runs",
    "Trash",
    "Triggers",
    "Values",
    "Workflows",
]
