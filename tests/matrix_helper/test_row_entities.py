"""Tests for the opt-in row entities."""

from __future__ import annotations

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_NAME
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.helpers.template import Template
from pytest_homeassistant.common import MockConfigEntry

from custom_components.matrix_helper.config_flow import RENAME_FIELD_SUFFIX
from custom_components.matrix_helper.const import (
    CONF_COLUMNS,
    CONF_ROW_ENTITIES,
    CONF_ROW_IDS,
    CONF_ROWS,
    DOMAIN,
    STORAGE_VERSION,
)
from custom_components.matrix_helper.row_ids import assign_row_ids, row_ids

from .conftest import ENTITY_ID, ENTRY_ID, STORAGE_KEY

COMFORT = "sensor.climate_profiles_comfort"
ECO = "sensor.climate_profiles_eco"
SLEEP = "sensor.climate_profiles_sleep"


@pytest.fixture
def rows_entry() -> MockConfigEntry:
    """Return a matrix entry with row entities turned on."""
    return MockConfigEntry(
        domain=DOMAIN,
        entry_id=ENTRY_ID,
        title="Climate Profiles",
        data={},
        options={
            CONF_NAME: "Climate Profiles",
            CONF_ROWS: ["Comfort", "Eco", "Sleep"],
            CONF_COLUMNS: ["Living Room", "Office"],
            CONF_ROW_ENTITIES: True,
        },
    )


@pytest.fixture
async def loaded_rows_entry(hass, rows_entry) -> MockConfigEntry:
    """Return the row-entities entry, set up."""
    rows_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(rows_entry.entry_id)
    await hass.async_block_till_done()
    return rows_entry


async def _configure_options(hass, entry, user_input):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    return await hass.config_entries.options.async_configure(
        result["flow_id"], user_input
    )


async def _set_cell(hass, row, column, value):
    await hass.services.async_call(
        DOMAIN,
        "set_cell",
        {"entity_id": ENTITY_ID, "row": row, "column": column, "value": value},
        blocking=True,
    )


def _row_entity_ids(hass, entry) -> set[str]:
    registry = er.async_get(hass)
    return {
        e.entity_id
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
        if e.domain == "sensor"
    }


# --- row IDs ----------------------------------------------------------------


def test_row_ids_default_to_keys():
    assert row_ids({CONF_ROWS: ["Comfort", "Living Room"]}) == [
        "comfort",
        "living_room",
    ]


def test_row_ids_ignore_mismatched_stored_ids():
    assert row_ids({CONF_ROWS: ["Comfort"], CONF_ROW_IDS: ["a", "b"]}) == ["comfort"]


def test_assign_row_ids_keeps_matching_and_renamed_rows():
    ids = assign_row_ids(
        ["Comfort", "Eco", "Sleep"],
        ["comfort", "eco", "sleep"],
        ["comfort", "Night", "Away"],
        {"Night": "Sleep"},
    )
    assert ids == ["comfort", "sleep", "away"]


def test_assign_row_ids_never_reuses_an_old_id():
    # "Sleep" was renamed to "Night" earlier, so it holds ID "sleep". Removing
    # Night and adding a new "Sleep" must not hand it Night's ID (and entity).
    ids = assign_row_ids(["Night"], ["sleep"], ["Sleep"], {})
    assert ids == ["sleep_2"]


# --- entities -----------------------------------------------------------------


@pytest.mark.usefixtures("loaded_entry")
async def test_off_by_default(hass):
    assert hass.states.async_entity_ids("sensor") == []


async def test_one_entity_per_row(hass, loaded_rows_entry):
    assert _row_entity_ids(hass, loaded_rows_entry) == {COMFORT, ECO, SLEEP}

    state = hass.states.get(COMFORT)
    assert state.state == "Comfort"
    assert state.attributes["friendly_name"] == "Climate Profiles Comfort"
    assert state.attributes["living_room"] is None
    assert state.attributes["office"] is None

    registry_entry = er.async_get(hass).entities[COMFORT]
    assert registry_entry.platform == DOMAIN
    assert registry_entry.unique_id == f"{ENTRY_ID}_comfort"


async def test_matrix_attributes_unchanged(hass, loaded_rows_entry):
    assert set(hass.states.get(ENTITY_ID).attributes) == {
        "rows",
        "columns",
        "row_labels",
        "column_labels",
        "data",
        "friendly_name",
        "icon",
    }


async def test_entities_follow_cell_edits(hass, loaded_rows_entry):
    eco_before = hass.states.get(ECO)

    await _set_cell(hass, "Comfort", "Living Room", 21.5)

    assert hass.states.get(COMFORT).attributes["living_room"] == 21.5
    # Other rows aren't rewritten.
    assert hass.states.get(ECO).last_updated == eco_before.last_updated


async def test_readme_templates(hass, loaded_rows_entry):
    await _set_cell(hass, "Comfort", "Office", 20.0)
    variables = {"profile_row": COMFORT}

    cells = Template("{{ states[profile_row].attributes }}", hass).async_render(
        variables
    )
    assert cells["office"] == 20.0
    cell = Template(
        "{{ state_attr(profile_row, 'living_room') | default(18, true) }}", hass
    ).async_render(variables)
    assert cell == 18


async def test_entities_load_stored_values(hass, hass_storage, rows_entry):
    hass_storage[STORAGE_KEY] = {
        "version": STORAGE_VERSION,
        "key": STORAGE_KEY,
        "data": {"data": {"eco": {"office": 17.0}}},
    }
    rows_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(rows_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(ECO).attributes["office"] == 17.0


async def test_turned_on_and_off_in_options(hass, loaded_entry):
    options = {CONF_ROWS: ["Comfort", "Eco", "Sleep"], CONF_COLUMNS: ["Office"]}

    result = await _configure_options(
        hass, loaded_entry, {**options, CONF_ROW_ENTITIES: True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert _row_entity_ids(hass, loaded_entry) == {COMFORT, ECO, SLEEP}

    result = await _configure_options(
        hass, loaded_entry, {**options, CONF_ROW_ENTITIES: False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert _row_entity_ids(hass, loaded_entry) == set()
    assert hass.states.get(COMFORT) is None
    assert loaded_entry.state is ConfigEntryState.LOADED


async def test_unload(hass, loaded_rows_entry):
    assert await hass.config_entries.async_unload(loaded_rows_entry.entry_id)
    await hass.async_block_till_done()
    assert loaded_rows_entry.state is ConfigEntryState.NOT_LOADED


async def test_rows_added_and_removed(hass, loaded_rows_entry):
    result = await _configure_options(
        hass,
        loaded_rows_entry,
        {
            CONF_ROWS: ["Comfort", "Eco", "Sleep", "Away"],
            CONF_COLUMNS: ["Living Room", "Office"],
            CONF_ROW_ENTITIES: True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    away = "sensor.climate_profiles_away"
    assert _row_entity_ids(hass, loaded_rows_entry) == {COMFORT, ECO, SLEEP, away}

    result = await _configure_options(
        hass,
        loaded_rows_entry,
        {
            CONF_ROWS: ["Comfort", "Away"],
            CONF_COLUMNS: ["Living Room", "Office"],
            CONF_ROW_ENTITIES: True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert _row_entity_ids(hass, loaded_rows_entry) == {COMFORT, away}
    assert hass.states.get(ECO) is None


async def _replace_sleep_with_night(hass, entry):
    result = await _configure_options(
        hass,
        entry,
        {
            CONF_ROWS: ["Comfort", "Eco", "Night"],
            CONF_COLUMNS: ["Living Room", "Office"],
            CONF_ROW_ENTITIES: True,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "rename_rows"
    assert [str(key) for key in result["data_schema"].schema] == [
        f"Sleep{RENAME_FIELD_SUFFIX}"
    ]
    return result


async def test_rename_keeps_entity_and_values(hass, loaded_rows_entry):
    await _set_cell(hass, "Sleep", "Office", 16.0)
    result = await _replace_sleep_with_night(hass, loaded_rows_entry)

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {f"Sleep{RENAME_FIELD_SUFFIX}": "Night"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    assert loaded_rows_entry.options[CONF_ROWS] == ["Comfort", "Eco", "Night"]
    assert loaded_rows_entry.options[CONF_ROW_IDS] == ["comfort", "eco", "sleep"]
    assert f"Sleep{RENAME_FIELD_SUFFIX}" not in loaded_rows_entry.options
    assert _row_entity_ids(hass, loaded_rows_entry) == {COMFORT, ECO, SLEEP}
    state = hass.states.get(SLEEP)
    assert state.state == "Night"
    assert state.attributes["friendly_name"] == "Climate Profiles Night"
    assert state.attributes["office"] == 16.0
    assert hass.states.get(ENTITY_ID).attributes["data"]["night"]["office"] == 16.0


async def test_rename_survives_another_reload(hass, loaded_rows_entry):
    result = await _replace_sleep_with_night(hass, loaded_rows_entry)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {f"Sleep{RENAME_FIELD_SUFFIX}": "Night"}
    )
    await hass.async_block_till_done()

    assert await hass.config_entries.async_reload(loaded_rows_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(SLEEP).state == "Night"


async def test_not_a_rename(hass, loaded_rows_entry):
    await _set_cell(hass, "Sleep", "Office", 16.0)
    result = await _replace_sleep_with_night(hass, loaded_rows_entry)

    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    night = "sensor.climate_profiles_night"
    assert _row_entity_ids(hass, loaded_rows_entry) == {COMFORT, ECO, night}
    assert hass.states.get(night).attributes["office"] is None


async def test_rename_target_picked_twice_rejected(hass, loaded_rows_entry):
    result = await _configure_options(
        hass,
        loaded_rows_entry,
        {
            CONF_ROWS: ["Comfort", "Night"],
            CONF_COLUMNS: ["Living Room", "Office"],
            CONF_ROW_ENTITIES: True,
        },
    )
    assert result["step_id"] == "rename_rows"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {f"Eco{RENAME_FIELD_SUFFIX}": "Night", f"Sleep{RENAME_FIELD_SUFFIX}": "Night"},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "duplicate_rename"}


async def test_rename_of_unloaded_matrix_moves_stored_values(
    hass, hass_storage, rows_entry
):
    hass_storage[STORAGE_KEY] = {
        "version": STORAGE_VERSION,
        "key": STORAGE_KEY,
        "data": {"data": {"sleep": {"office": 16.0}}},
    }
    rows_entry.add_to_hass(hass)
    result = await _replace_sleep_with_night(hass, rows_entry)

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {f"Sleep{RENAME_FIELD_SUFFIX}": "Night"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY

    stored = await Store(hass, STORAGE_VERSION, STORAGE_KEY).async_load()
    assert stored["data"]["night"]["office"] == 16.0
    assert "sleep" not in stored["data"]


@pytest.mark.usefixtures("loaded_entry")
async def test_no_rename_step_without_row_entities(hass, matrix_config_entry):
    result = await _configure_options(
        hass,
        matrix_config_entry,
        {CONF_ROWS: ["Comfort", "Eco", "Night"], CONF_COLUMNS: ["Office"]},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
