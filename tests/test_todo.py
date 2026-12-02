"""Tests for the Nimblist todo platform (setup + entity behaviour)."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.nimblist.const import CONF_API_TOKEN, CONF_BASE_URL, DOMAIN

BASE = "https://nimblist.test"
LISTS_URL = f"{BASE}/api/shoppinglists"
PANTRY_URL = f"{BASE}/api/pantry"
ENTITY_ID = "todo.groceries"


def _lists_payload() -> list[dict[str, Any]]:
    return [
        {
            "id": "l1",
            "name": "Groceries",
            "isTemplate": False,
            "items": [
                {"id": "i1", "name": "Milk", "quantity": "2", "isChecked": False,
                 "shoppingListId": "l1", "categoryId": "c1", "subCategoryId": None},
                {"id": "i2", "name": "Eggs", "quantity": None, "isChecked": True,
                 "shoppingListId": "l1", "categoryId": None, "subCategoryId": None},
            ],
        },
        {"id": "t1", "name": "Template", "isTemplate": True, "items": []},
    ]


def _entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id="u1",
        data={CONF_BASE_URL: BASE, CONF_API_TOKEN: "nbl_t"},
    )


async def _setup(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    entry: MockConfigEntry | None = None,
) -> MockConfigEntry:
    aioclient_mock.get(LISTS_URL, json=_lists_payload())
    aioclient_mock.get(PANTRY_URL, json=[])
    if entry is None:
        entry = _entry()
        entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_setup_creates_entity_excluding_template(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    entry = await _setup(hass, aioclient_mock)

    assert entry.state is ConfigEntryState.LOADED
    state = hass.states.get(ENTITY_ID)
    assert state is not None
    assert state.state == "1"  # one incomplete item (Milk)
    # The template list did not create an entity.
    assert hass.states.get("todo.template") is None

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_get_items_maps_fields(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    await _setup(hass, aioclient_mock)

    result = await hass.services.async_call(
        "todo", "get_items", {ATTR_ENTITY_ID: ENTITY_ID}, blocking=True, return_response=True
    )
    items = result[ENTITY_ID]["items"]
    by_uid = {i["uid"]: i for i in items}

    assert by_uid["i1"]["summary"] == "Milk"
    assert by_uid["i1"]["status"] == "needs_action"
    assert by_uid["i1"]["description"] == "2"  # quantity → description
    assert by_uid["i2"]["status"] == "completed"


async def test_add_item_posts_to_api(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    await _setup(hass, aioclient_mock)
    aioclient_mock.post(f"{BASE}/api/items", json={"id": "i3"}, status=201)

    await hass.services.async_call(
        "todo", "add_item", {ATTR_ENTITY_ID: ENTITY_ID, "item": "Bread"}, blocking=True
    )

    post = [c for c in aioclient_mock.mock_calls if c[0] == "POST"][-1]
    _, _, body, _ = post
    assert body["name"] == "Bread"
    assert body["shoppingListId"] == "l1"
    assert body["isChecked"] is False


async def test_update_item_preserves_quantity_and_category(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    await _setup(hass, aioclient_mock)
    aioclient_mock.put(f"{BASE}/api/items/i1", status=204)

    # Mark Milk complete (status only) — quantity "2" and category c1 must survive.
    await hass.services.async_call(
        "todo",
        "update_item",
        {ATTR_ENTITY_ID: ENTITY_ID, "item": "i1", "status": "completed"},
        blocking=True,
    )

    put = [c for c in aioclient_mock.mock_calls if c[0] == "PUT"][-1]
    _, _, body, _ = put
    assert body["isChecked"] is True
    assert body["quantity"] == "2"
    assert body["categoryId"] == "c1"


async def test_remove_item_deletes_via_api(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    await _setup(hass, aioclient_mock)
    aioclient_mock.delete(f"{BASE}/api/items/i2", status=204)

    await hass.services.async_call(
        "todo", "remove_item", {ATTR_ENTITY_ID: ENTITY_ID, "item": "i2"}, blocking=True
    )

    assert any(c[0] == "DELETE" and str(c[1]).endswith("/api/items/i2") for c in aioclient_mock.mock_calls)


async def test_list_removal_removes_entity(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    entry = await _setup(hass, aioclient_mock)
    assert hass.states.get(ENTITY_ID) is not None

    # The next poll returns no lists → the entity should be removed.
    aioclient_mock.clear_requests()
    aioclient_mock.get(LISTS_URL, json=[])
    await entry.runtime_data.lists_coordinator.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.get(ENTITY_ID) is None


async def test_list_deleted_while_running_removes_registry_entry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    # #1485: removing only the live entity left the registry entry behind, so the list came
    # back as an unavailable ghost after a restart. The registry entry must go too.
    entry = await _setup(hass, aioclient_mock)
    registry = er.async_get(hass)
    assert registry.async_get(ENTITY_ID) is not None

    aioclient_mock.clear_requests()
    aioclient_mock.get(LISTS_URL, json=[lst for lst in _lists_payload() if lst["id"] != "l1"])
    aioclient_mock.get(PANTRY_URL, json=[])
    await entry.runtime_data.lists_coordinator.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.get(ENTITY_ID) is None
    assert registry.async_get(ENTITY_ID) is None
    assert registry.async_get_entity_id("todo", DOMAIN, "l1") is None
    # The pantry entity is not a list and must survive the reconcile.
    assert registry.async_get_entity_id("todo", DOMAIN, "u1_pantry") is not None

    # A reload (~ a restart) does not resurrect it.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY_ID) is None
    assert registry.async_get_entity_id("todo", DOMAIN, "l1") is None


async def test_list_deleted_while_offline_orphan_removed_at_setup(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    # #1485: a list deleted while HA was down was never seen by the running listener, so its
    # registry entry was restored as an unavailable ghost on every start. Setup must reconcile
    # the registry against the lists the API returns.
    entry = _entry()
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    orphan = registry.async_get_or_create(
        "todo", DOMAIN, "deleted-list", config_entry=entry, suggested_object_id="old_list"
    )
    kept = registry.async_get_or_create(
        "todo", DOMAIN, "l1", config_entry=entry, suggested_object_id="groceries"
    )
    # Another integration's todo entity is not ours to remove, whatever its unique id.
    other_entry = MockConfigEntry(domain="other")
    other_entry.add_to_hass(hass)
    foreign = registry.async_get_or_create(
        "todo", "other", "deleted-list", config_entry=other_entry
    )

    await _setup(hass, aioclient_mock, entry)

    assert registry.async_get(orphan.entity_id) is None
    assert hass.states.get(orphan.entity_id) is None
    assert registry.async_get(kept.entity_id) is not None
    assert hass.states.get(kept.entity_id) is not None
    assert registry.async_get(foreign.entity_id) is not None
    assert registry.async_get_entity_id("todo", DOMAIN, "u1_pantry") is not None
    # Sensors belong to the same config entry and must be left alone.
    assert any(
        e.domain == "sensor" for e in er.async_entries_for_config_entry(registry, entry.entry_id)
    )


@pytest.mark.parametrize(
    "mock_kwargs",
    [
        {"status": 500},
        {"status": 204},  # empty body: a failed fetch, not "no lists"
        {"json": {"error": "boom"}},  # not a list
    ],
    ids=["server-error", "empty-body", "malformed-body"],
)
async def test_failed_fetch_does_not_remove_entities(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_kwargs: dict[str, Any]
) -> None:
    # #1485: a transient failure must never be read as "every list was deleted".
    entry = await _setup(hass, aioclient_mock)
    registry = er.async_get(hass)
    coordinator = entry.runtime_data.lists_coordinator

    aioclient_mock.clear_requests()
    aioclient_mock.get(LISTS_URL, **mock_kwargs)
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.last_update_success is False
    assert registry.async_get(ENTITY_ID) is not None
    state = hass.states.get(ENTITY_ID)
    assert state is not None
    assert state.state == "unavailable"

    # Recovery: the next good poll brings the entity straight back.
    aioclient_mock.clear_requests()
    aioclient_mock.get(LISTS_URL, json=_lists_payload())
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY_ID).state == "1"


async def test_update_swallows_conflict(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    await _setup(hass, aioclient_mock)
    aioclient_mock.put(f"{BASE}/api/items/i1", status=409)

    # A concurrent-delete 409 must not bubble up as a service error.
    await hass.services.async_call(
        "todo",
        "update_item",
        {ATTR_ENTITY_ID: ENTITY_ID, "item": "i1", "status": "completed"},
        blocking=True,
    )


async def test_delete_swallows_missing_item(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    await _setup(hass, aioclient_mock)
    # A concurrently-deleted item returns 404 → treated as an idempotent success, not an error (#1125).
    aioclient_mock.delete(f"{BASE}/api/items/i2", status=404)

    await hass.services.async_call(
        "todo", "remove_item", {ATTR_ENTITY_ID: ENTITY_ID, "item": "i2"}, blocking=True
    )


async def test_add_item_wraps_connection_error(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    # A non-auth/non-gone API failure (500) must surface as a clean HomeAssistantError, not a raw
    # NimblistConnectionError traceback (#1282).
    await _setup(hass, aioclient_mock)
    aioclient_mock.post(f"{BASE}/api/items", status=500)

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "todo", "add_item", {ATTR_ENTITY_ID: ENTITY_ID, "item": "Bread"}, blocking=True
        )


async def test_add_item_rejects_overlong_name(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    # Item.Name is [MaxLength(200)] on the API; reject over-length up front instead of an opaque
    # 400, and don't even hit the API (#1282).
    await _setup(hass, aioclient_mock)

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "todo",
            "add_item",
            {ATTR_ENTITY_ID: ENTITY_ID, "item": "x" * 201},
            blocking=True,
        )

    assert not [c for c in aioclient_mock.mock_calls if c[0] == "POST"]
