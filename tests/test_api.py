"""Tests for the Nimblist API client."""

from __future__ import annotations

import aiohttp
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.nimblist.api import (
    NimblistApiClient,
    NimblistAuthError,
    NimblistConnectionError,
    NimblistItemGoneError,
)

BASE = "https://nimblist.test"
TOKEN = "nbl_test"


def _client(hass: HomeAssistant) -> NimblistApiClient:
    return NimblistApiClient(BASE, TOKEN, async_get_clientsession(hass))


async def test_validate_returns_userinfo_and_sends_api_key(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{BASE}/api/auth/userinfo", json={"userId": "u1", "email": "a@b.c"})

    info = await _client(hass).async_validate()

    assert info["userId"] == "u1"
    _, _, _, headers = aioclient_mock.mock_calls[-1]
    assert headers["X-Api-Key"] == TOKEN


async def test_validate_raises_auth_error_on_401(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{BASE}/api/auth/userinfo", status=401)
    with pytest.raises(NimblistAuthError):
        await _client(hass).async_validate()


async def test_get_lists_returns_payload(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    lists = [{"id": "l1", "name": "Groceries", "isTemplate": False, "items": []}]
    aioclient_mock.get(f"{BASE}/api/shoppinglists", json=lists)

    assert await _client(hass).async_get_lists() == lists


async def test_get_lists_empty_array_is_valid(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    # A genuine `[]` means the user has no lists — a successful, authoritative answer.
    aioclient_mock.get(f"{BASE}/api/shoppinglists", json=[])

    assert await _client(hass).async_get_lists() == []


@pytest.mark.parametrize(
    "mock_kwargs",
    [{"status": 204}, {"json": {"error": "boom"}}],
    ids=["empty-body", "not-a-list"],
)
async def test_get_lists_non_list_body_is_connection_error(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_kwargs: dict
) -> None:
    # #1485: a missing/malformed body must not be read as "no lists" — the coordinator would then
    # delete every list entity.
    aioclient_mock.get(f"{BASE}/api/shoppinglists", **mock_kwargs)
    with pytest.raises(NimblistConnectionError):
        await _client(hass).async_get_lists()


async def test_add_item_posts_expected_body(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{BASE}/api/items", json={"id": "i1"}, status=201)

    await _client(hass).async_add_item("l1", "Milk", quantity="2", checked=False)

    _, _, body, _ = aioclient_mock.mock_calls[-1]
    assert body == {"name": "Milk", "quantity": "2", "isChecked": False, "shoppingListId": "l1"}


async def test_update_item_preserves_quantity_and_category(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.put(f"{BASE}/api/items/i1", status=204)

    # Full current item with only isChecked flipped — quantity/category must survive.
    item = {
        "id": "i1",
        "name": "Milk",
        "quantity": "2",
        "isChecked": True,
        "shoppingListId": "l1",
        "categoryId": "c1",
        "subCategoryId": "s1",
    }
    await _client(hass).async_update_item(item)

    _, _, body, _ = aioclient_mock.mock_calls[-1]
    assert body["isChecked"] is True
    assert body["quantity"] == "2"
    assert body["categoryId"] == "c1"
    assert body["subCategoryId"] == "s1"
    assert body["shoppingListId"] == "l1"


async def test_update_item_raises_gone_on_409(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.put(f"{BASE}/api/items/i1", status=409)
    item = {"id": "i1", "name": "Milk", "isChecked": True, "shoppingListId": "l1"}
    with pytest.raises(NimblistItemGoneError):
        await _client(hass).async_update_item(item)


async def test_delete_item_succeeds_on_204(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.delete(f"{BASE}/api/items/i1", status=204)
    await _client(hass).async_delete_item("i1")  # no exception


async def test_delete_item_raises_gone_on_404(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    # A concurrently-deleted item returns 404; the client treats a write-to-missing as "gone"
    # (idempotent), not a transport failure (#1125).
    aioclient_mock.delete(f"{BASE}/api/items/i1", status=404)
    with pytest.raises(NimblistItemGoneError):
        await _client(hass).async_delete_item("i1")


async def test_update_item_raises_gone_on_404(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.put(f"{BASE}/api/items/i1", status=404)
    item = {"id": "i1", "name": "Milk", "isChecked": True, "shoppingListId": "l1"}
    with pytest.raises(NimblistItemGoneError):
        await _client(hass).async_update_item(item)


async def test_get_404_is_connection_error_not_gone(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    # A 404 on a GET usually means a wrong base URL, so it must NOT be swallowed as "gone".
    aioclient_mock.get(f"{BASE}/api/shoppinglists", status=404)
    with pytest.raises(NimblistConnectionError):
        await _client(hass).async_get_lists()


async def test_connection_error_wraps_transport_failure(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{BASE}/api/shoppinglists", exc=aiohttp.ClientError())
    with pytest.raises(NimblistConnectionError):
        await _client(hass).async_get_lists()


async def test_unexpected_status_raises_connection_error(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{BASE}/api/shoppinglists", status=500)
    with pytest.raises(NimblistConnectionError):
        await _client(hass).async_get_lists()


# --- Pantry ---------------------------------------------------------------------------


async def test_get_pantry_returns_payload(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    pantry = [{"id": "p1", "name": "Butter", "quantity": "1 pack", "estimatedUseBy": None}]
    aioclient_mock.get(f"{BASE}/api/pantry", json=pantry)

    assert await _client(hass).async_get_pantry() == pantry


async def test_get_pantry_returns_empty_list_on_204(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    # A 204 (or a null body) must normalise to [] so the coordinator never iterates None.
    aioclient_mock.get(f"{BASE}/api/pantry", status=204)
    assert await _client(hass).async_get_pantry() == []


async def test_add_pantry_item_posts_expected_body(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{BASE}/api/pantry", json={"id": "p1"}, status=201)

    await _client(hass).async_add_pantry_item("Butter", quantity="1 pack")

    method, _, body, headers = aioclient_mock.mock_calls[-1]
    assert method == "POST"
    assert body == {"name": "Butter", "quantity": "1 pack"}
    assert headers["X-Api-Key"] == TOKEN


async def test_update_pantry_item_sends_only_name_and_quantity(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.put(f"{BASE}/api/pantry/p1", status=204)

    # A full DTO with server-derived fields — only name + quantity must be sent.
    item = {
        "id": "p1",
        "name": "Butter",
        "quantity": "2 packs",
        "categoryId": "c1",
        "categoryName": "Dairy",
        "estimatedUseBy": "2026-08-01T00:00:00Z",
        "useBySource": "foodkeeper",
    }
    await _client(hass).async_update_pantry_item(item)

    _, _, body, _ = aioclient_mock.mock_calls[-1]
    assert body == {"name": "Butter", "quantity": "2 packs"}


async def test_update_pantry_item_raises_gone_on_409(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.put(f"{BASE}/api/pantry/p1", status=409)
    with pytest.raises(NimblistItemGoneError):
        await _client(hass).async_update_pantry_item({"id": "p1", "name": "Butter"})


async def test_update_pantry_item_raises_gone_on_404(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.put(f"{BASE}/api/pantry/p1", status=404)
    with pytest.raises(NimblistItemGoneError):
        await _client(hass).async_update_pantry_item({"id": "p1", "name": "Butter"})


async def test_delete_pantry_item_succeeds_on_204(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.delete(f"{BASE}/api/pantry/p1", status=204)
    await _client(hass).async_delete_pantry_item("p1")  # no exception


async def test_delete_pantry_item_raises_gone_on_404(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.delete(f"{BASE}/api/pantry/p1", status=404)
    with pytest.raises(NimblistItemGoneError):
        await _client(hass).async_delete_pantry_item("p1")


async def test_add_pantry_item_auth_error_on_401(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{BASE}/api/pantry", status=401)
    with pytest.raises(NimblistAuthError):
        await _client(hass).async_add_pantry_item("Butter")


async def test_get_pantry_500_raises_connection_error(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{BASE}/api/pantry", status=500)
    with pytest.raises(NimblistConnectionError):
        await _client(hass).async_get_pantry()
