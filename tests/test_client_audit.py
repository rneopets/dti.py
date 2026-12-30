from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from dti import Client


def test_search_rejects_conflicting_params(client: Client) -> None:
    with pytest.raises(ValueError, match="item_name"):
        client.search(query="hat", item_name="Top Hat")
    with pytest.raises(ValueError, match="item_ids"):
        client.search(query="hat", item_ids=[1])
    with pytest.raises(ValueError, match="species_id"):
        client.search(query="hat", species_id=1)
    with pytest.raises(ValueError, match="per_page"):
        client.search(query="hat", per_page=0)


def test_search_query_alone_is_valid(client: Client) -> None:
    # no conflict, just builds an iterator without hitting the network
    assert client.search(query="hat") is not None


@pytest.mark.asyncio()
async def test_fetch_all_appearances_tolerates_null_color(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    color = (await client.all_colors())[0]
    calls: list[dict[str, Any]] = []

    async def fake_fetch(
        self: Any,
        color: Any,
        /,
        item_ids: Any,
        size: Any,
    ) -> dict[str, Any]:
        calls.append({"item_ids": item_ids})
        return {"color": None, "items": []}

    monkeypatch.setattr(
        type(client._state.http),
        "fetch_all_appearances_for_color",
        fake_fetch,
    )
    result = await client.fetch_all_appearances(color=color, item_id=0)
    assert result == []
    # item_id=0 must not be treated as "absent"
    assert calls[0]["item_ids"] == [0]


@pytest.mark.asyncio()
async def test_invalidate_clears_alt_styles(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_update(self: Any, force: bool = False) -> Any:
        return self

    monkeypatch.setattr(type(client._state), "_update", fake_update)
    client._state._alt_styles[31] = {92370: object()}  # type: ignore[dict-item]
    await client.invalidate()
    assert client._state._alt_styles == {}
