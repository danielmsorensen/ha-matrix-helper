"""Config flow for Matrix Helper."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_NAME
from homeassistant.helpers import selector
from homeassistant.helpers.schema_config_entry_flow import (
    SchemaCommonFlowHandler,
    SchemaConfigFlowHandler,
    SchemaFlowError,
    SchemaFlowFormStep,
)
from homeassistant.util import slugify

from .const import CONF_COLUMNS, CONF_ROW_ENTITIES, CONF_ROW_IDS, CONF_ROWS, DOMAIN
from .matrix import async_rename_stored_rows, matrix_store
from .row_ids import assign_row_ids, row_ids

STEP_RENAME_ROWS = "rename_rows"
# Marks the options-in-progress as needing the rename step; never saved.
_RENAMES_PENDING = "_renames_pending"
# Rename-step fields are keyed by old label plus this, so they can't clash with
# an option key (the schema flow drops options named like omitted fields).
RENAME_FIELD_SUFFIX = " →"


def _has_duplicates(labels: list[str]) -> bool:
    """Check whether any two labels are equal case-insensitively or share a slug."""
    seen_values: set[str] = set()
    seen_slugs: set[str] = set()
    for label in labels:
        value_key = label.casefold()
        slug_key = slugify(label)
        if value_key in seen_values or slug_key in seen_slugs:
            return True
        seen_values.add(value_key)
        seen_slugs.add(slug_key)
    return False


async def _validate_rows_and_columns(
    _handler: SchemaCommonFlowHandler, user_input: dict[str, Any]
) -> dict[str, Any]:
    """Validate name/rows/columns; strip whitespace and drop empty labels."""
    if CONF_NAME in user_input:
        user_input[CONF_NAME] = user_input[CONF_NAME].strip()

    rows = [r.strip() for r in user_input[CONF_ROWS] if r.strip()]
    columns = [c.strip() for c in user_input[CONF_COLUMNS] if c.strip()]

    if not rows:
        msg = "rows_required"
        raise SchemaFlowError(msg)
    if not columns:
        msg = "columns_required"
        raise SchemaFlowError(msg)
    if _has_duplicates(rows):
        msg = "duplicate_rows"
        raise SchemaFlowError(msg)
    if _has_duplicates(columns):
        msg = "duplicate_columns"
        raise SchemaFlowError(msg)

    user_input[CONF_ROWS] = rows
    user_input[CONF_COLUMNS] = columns
    return user_input


async def _validate_options(
    handler: SchemaCommonFlowHandler, user_input: dict[str, Any]
) -> dict[str, Any]:
    """Validate the options; ask about renames if row entities are on."""
    user_input = await _validate_rows_and_columns(handler, user_input)
    old_options = handler.parent_handler.config_entry.options
    old_rows: list[str] = old_options[CONF_ROWS]
    new_rows: list[str] = user_input[CONF_ROWS]
    old_keys = {slugify(label) for label in old_rows}
    new_keys = {slugify(label) for label in new_rows}
    removed = [label for label in old_rows if slugify(label) not in new_keys]
    added = [label for label in new_rows if slugify(label) not in old_keys]

    if user_input.get(CONF_ROW_ENTITIES) and removed and added:
        handler.flow_state["removed"] = removed
        handler.flow_state["added"] = added
        user_input[_RENAMES_PENDING] = True
    else:
        user_input[CONF_ROW_IDS] = assign_row_ids(
            old_rows, row_ids(old_options), new_rows, {}
        )
    return user_input


async def _next_after_init(options: dict[str, Any]) -> str | None:
    return STEP_RENAME_ROWS if options.get(_RENAMES_PENDING) else None


async def _rename_schema(handler: SchemaCommonFlowHandler) -> vol.Schema:
    targets = selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=handler.flow_state["added"],
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )
    return vol.Schema(
        {
            vol.Optional(f"{label}{RENAME_FIELD_SUFFIX}"): targets
            for label in handler.flow_state["removed"]
        }
    )


async def _validate_renames(
    handler: SchemaCommonFlowHandler, user_input: dict[str, Any]
) -> dict[str, Any]:
    """Assign row IDs, and move each renamed row's values to its new label."""
    renames = {
        new: field.removesuffix(RENAME_FIELD_SUFFIX)
        for field, new in user_input.items()
        if new
    }
    if len(renames) != sum(1 for new in user_input.values() if new):
        msg = "duplicate_rename"
        raise SchemaFlowError(msg)

    entry = handler.parent_handler.config_entry
    handler.options.pop(_RENAMES_PENDING, None)
    ids = assign_row_ids(
        entry.options[CONF_ROWS],
        row_ids(entry.options),
        handler.options[CONF_ROWS],
        renames,
    )
    key_renames = {slugify(old): slugify(new) for new, old in renames.items()}
    if key_renames:
        if entry.state is ConfigEntryState.LOADED:
            await entry.runtime_data.matrix.async_rename_rows(key_renames)
        else:
            store = matrix_store(handler.parent_handler.hass, entry.entry_id)
            await async_rename_stored_rows(store, key_renames)
    # Only the IDs go into the options, not the per-row fields.
    return {CONF_ROW_IDS: ids}


ROWS_AND_COLUMNS_SCHEMA = {
    vol.Required(CONF_ROWS): selector.SelectSelector(
        selector.SelectSelectorConfig(options=[], custom_value=True, multiple=True)
    ),
    vol.Required(CONF_COLUMNS): selector.SelectSelector(
        selector.SelectSelectorConfig(options=[], custom_value=True, multiple=True)
    ),
}

CONFIG_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NAME): selector.TextSelector(),
        **ROWS_AND_COLUMNS_SCHEMA,
    }
)

OPTIONS_SCHEMA = vol.Schema(
    {
        **ROWS_AND_COLUMNS_SCHEMA,
        vol.Optional(CONF_ROW_ENTITIES, default=False): selector.BooleanSelector(),
    }
)

CONFIG_FLOW = {
    "user": SchemaFlowFormStep(
        CONFIG_SCHEMA, validate_user_input=_validate_rows_and_columns
    ),
}

OPTIONS_FLOW = {
    "init": SchemaFlowFormStep(
        OPTIONS_SCHEMA,
        validate_user_input=_validate_options,
        next_step=_next_after_init,
    ),
    STEP_RENAME_ROWS: SchemaFlowFormStep(
        _rename_schema,
        validate_user_input=_validate_renames,
        suggested_values=None,
    ),
}


class MatrixHelperConfigFlow(SchemaConfigFlowHandler, domain=DOMAIN):
    """Handle a config or options flow for Matrix Helper."""

    config_flow = CONFIG_FLOW
    options_flow = OPTIONS_FLOW
    # options_flow_reloads=True makes SchemaConfigFlowHandler use
    # SchemaOptionsFlowHandlerWithReload, which raises ValueError at flow-finish
    # time if this integration also registers its own config-entry update
    # listener (hass.config_entries.async_add_update_listener /
    # entry.add_update_listener) — never add one.
    options_flow_reloads = True

    def async_config_entry_title(self, options: Mapping[str, Any]) -> str:
        """Return config entry title."""
        return options[CONF_NAME]
