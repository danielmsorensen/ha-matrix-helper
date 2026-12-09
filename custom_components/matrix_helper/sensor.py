"""Row entities: one sensor per matrix row, with the row's cells as attributes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import CONF_NAME
from homeassistant.core import callback

from .const import CONF_ROWS
from .row_ids import row_ids

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from . import MatrixHelperConfigEntry
    from .matrix import MatrixHelperEntity


def row_unique_id(entry_id: str, row_id: str) -> str:
    """Return a row entity's unique ID."""
    return f"{entry_id}_{row_id}"


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: MatrixHelperConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one entity per row of the entry's matrix."""
    matrix = entry.runtime_data.matrix
    async_add_entities(
        MatrixRowEntity(matrix, entry, key, label, row_id)
        for key, label, row_id in zip(
            matrix.rows, entry.options[CONF_ROWS], row_ids(entry.options), strict=True
        )
    )


class MatrixRowEntity(SensorEntity):
    """One matrix row: state is its label, attributes are column key -> value."""

    _attr_should_poll = False
    _attr_icon = "mdi:table-row"

    def __init__(
        self,
        matrix: MatrixHelperEntity,
        entry: MatrixHelperConfigEntry,
        key: str,
        label: str,
        row_id: str,
    ) -> None:
        """Build the entity for one row."""
        self._matrix = matrix
        self._key = key
        self._attr_unique_id = row_unique_id(entry.entry_id, row_id)
        self._attr_name = f"{entry.options[CONF_NAME]} {label}"
        self._attr_native_value = label

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the row's cells."""
        return self._matrix.row_values(self._key)

    async def async_added_to_hass(self) -> None:
        """Follow the matrix's edits."""
        self.async_on_remove(self._matrix.async_add_listener(self._rows_changed))

    @callback
    def _rows_changed(self, rows: set[str]) -> None:
        if self._key in rows:
            self.async_write_ha_state()
