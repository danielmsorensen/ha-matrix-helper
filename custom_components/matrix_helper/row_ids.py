"""Stable row IDs, which keep a row's entity through renames."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.util import slugify

from .const import CONF_ROW_IDS, CONF_ROWS

if TYPE_CHECKING:
    from collections.abc import Mapping


def row_ids(options: Mapping[str, Any]) -> list[str]:
    """Return the row IDs stored in an entry's options, parallel to its rows."""
    rows = options[CONF_ROWS]
    ids = options.get(CONF_ROW_IDS)
    if isinstance(ids, list) and len(ids) == len(rows):
        return list(ids)
    return [slugify(label) for label in rows]


def assign_row_ids(
    old_rows: list[str],
    old_ids: list[str],
    new_rows: list[str],
    renames: Mapping[str, str],
) -> list[str]:
    """
    Return IDs for new_rows, given the previous rows and their IDs.

    A row keeps its ID if its key is unchanged, or if `renames` (new label ->
    old label) maps it to an old row. Other rows get their key as ID, suffixed
    if that's already taken by any old or kept row.
    """
    id_by_key = {
        slugify(label): id_ for label, id_ in zip(old_rows, old_ids, strict=True)
    }
    id_by_label = dict(zip(old_rows, old_ids, strict=True))
    ids: list[str | None] = [
        id_by_key.get(slugify(label))
        or (id_by_label.get(renames[label]) if label in renames else None)
        for label in new_rows
    ]
    taken = set(old_ids) | {id_ for id_ in ids if id_ is not None}
    result: list[str] = []
    for label, kept_id in zip(new_rows, ids, strict=True):
        if kept_id is not None:
            result.append(kept_id)
            continue
        base = new_id = slugify(label)
        suffix = 2
        while new_id in taken:
            new_id = f"{base}_{suffix}"
            suffix += 1
        taken.add(new_id)
        result.append(new_id)
    return result
