from __future__ import annotations

from typing import Any, Callable, Mapping, TypeVar

from lodol._transport import APIRequest, APIResponse, expect_list, expect_object

T = TypeVar("T")


def object_id(value: Any, model: type | tuple[type, ...], noun: str) -> str:
    """The id of a workflow, run, folder or the like, given either the id or
    the object itself (any of ``model``, when several stand for one)."""
    models = model if isinstance(model, tuple) else (model,)
    if isinstance(value, models):
        ident = str(getattr(value, "id", ""))
    elif isinstance(value, str):
        ident = value.strip()
    else:
        raise TypeError(
            f"Expected a {noun} id or a {models[0].__name__}, not "
            f"{type(value).__name__}"
        )
    if not ident:
        raise ValueError(f"The {noun} id is empty")
    return ident


def text(value: Any, name: str) -> str:
    """A piece of text a call was given, checked before anything is sent."""
    if not isinstance(value, str):
        raise TypeError(f"{name} must be text, not {type(value).__name__}")
    if not value.strip():
        raise ValueError(f"{name} is empty")
    return value


def list_request(
    path: str, filters: Mapping[str, str | list[str]], cursor: str | None, size: int
) -> APIRequest:
    """One page of a list: every list takes ``limit`` and ``cursor``."""
    params: dict[str, str | list[str]] = {**filters, "limit": str(size)}
    if cursor is not None:
        params["cursor"] = cursor
    return APIRequest("GET", path, params=params)


def parse_page(
    response: APIResponse,
    context: str,
    key: str,
    parse: Callable[[dict[str, Any]], T],
) -> tuple[list[T], str | None]:
    """A page of a list: its items, and the cursor of the next page, or
    ``None`` after the last."""
    body = expect_object(response, context)
    items = expect_list(body.get(key), f"{context} field '{key}'", response)
    next_cursor = body.get("next_cursor")
    return [parse(item) for item in items], (str(next_cursor) if next_cursor else None)


def restore_with(item_type: str) -> str:
    """Where to restore something of this type from the Trash, as the end of
    a sentence."""
    if item_type in ("workflow", "folder"):
        return f"restore it with lodol.{item_type}s.restore"
    return "restore it in Lodol"
