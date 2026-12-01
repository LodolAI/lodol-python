from __future__ import annotations

from typing import Any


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


def offset_cursor(body: dict[str, Any]) -> str | None:
    """The next page of a list paged by offset, as a cursor, or ``None``
    after the last."""
    next_offset = body.get("next_offset")
    if isinstance(next_offset, int) and not isinstance(next_offset, bool):
        return str(next_offset)
    return None
