from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import httpx
import pytest

from dti.enums import LayerImageSize, PetPose
from dti.errors import (
    GraphQLException,
    HTTPException,
    InvalidColorSpeciesPair,
    InvalidPairBytes,
)
from dti.iterators import ItemSearchNames
from dti.models import Neopet, PetAppearance
from dti.state import BitField, ValidField, _NameDict

if TYPE_CHECKING:
    from dti import Client


class _Named:
    def __init__(self, name: str) -> None:
        self.name = name


def test_name_dict_get_uses_name_index() -> None:
    d: _NameDict[_Named] = _NameDict({"1": _Named("Blue")})
    assert d["blue"] is d["1"]
    # dict.get would bypass the secondary index; the override must not
    assert d.get("blue") is d["1"]
    assert d.get("nope") is None


def test_name_dict_update_rebuilds_index() -> None:
    d: _NameDict[_Named] = _NameDict()
    d.update({"2": _Named("Red")})
    assert d["red"] is d["2"]
    assert d.get("red") is d["2"]


def test_name_dict_getitem_raises_keyerror() -> None:
    d: _NameDict[_Named] = _NameDict({"1": _Named("Blue")})
    with pytest.raises(KeyError):
        d["missing"]
    assert d.get("missing", "fallback") == "fallback"


def _response(status: int, body: bytes) -> httpx.Response:
    return httpx.Response(
        status,
        content=body,
        request=httpx.Request("POST", "https://impress-2020.openneo.net/api/graphql"),
    )


@pytest.mark.asyncio()
async def test_query_raises_graphql_exception_on_error_body(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_post(*args: Any, **kwargs: Any) -> httpx.Response:
        return _response(200, b'{"errors":[{"message":"boom"}]}')

    monkeypatch.setattr(client._state.http._client, "post", fake_post)
    with pytest.raises(GraphQLException, match="boom"):
        await client._state.http.fetch_outfit(id=1, size=LayerImageSize.SIZE_600)


@pytest.mark.asyncio()
async def test_query_raises_on_non_2xx_with_errors(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_post(*args: Any, **kwargs: Any) -> httpx.Response:
        return _response(400, b'{"errors":[{"message":"bad input"}]}')

    monkeypatch.setattr(client._state.http._client, "post", fake_post)
    with pytest.raises(GraphQLException, match="bad input"):
        await client._state.http.fetch_outfit(id=1, size=LayerImageSize.SIZE_600)


@pytest.mark.asyncio()
async def test_query_raises_http_exception_on_non_2xx_without_errors(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_post(*args: Any, **kwargs: Any) -> httpx.Response:
        return _response(500, b"{}")

    monkeypatch.setattr(client._state.http._client, "post", fake_post)
    with pytest.raises(HTTPException):
        await client._state.http.fetch_outfit(id=1, size=LayerImageSize.SIZE_600)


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
async def test_item_search_names_yields_none_for_missing() -> None:
    async def fake_query(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        return {"data": {"itemsByName": None}}

    state = SimpleNamespace(http=SimpleNamespace(_query=fake_query))
    search = ItemSearchNames(names=["nope"], state=state)  # type: ignore[arg-type]
    assert await search.flatten() == [None]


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
async def test_fetch_assets_for_invalid_pose_raises(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    species = await client.get_species("Grundo")
    color = await client.get_color("Mallow")

    async def fake_check(
        self: Any,
        *,
        species_id: int,
        color_id: int,
        pose: Any = None,
    ) -> bool:
        # the combo exists, but not in the requested pose
        return pose is None

    monkeypatch.setattr(type(client._state), "_check", fake_check)
    with pytest.raises(InvalidColorSpeciesPair, match="pose"):
        await Neopet._fetch_assets_for(
            species=species,
            color=color,
            pose=PetPose.HAPPY_MASC,
            state=client._state,
        )


@pytest.mark.asyncio()
async def test_fetch_assets_for_null_appearance_raises(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    species = await client.get_species("Grundo")
    color = await client.get_color("Mallow")

    async def fake_check(
        self: Any,
        *,
        species_id: int,
        color_id: int,
        pose: Any = None,
    ) -> bool:
        return True

    async def fake_fetch_assets(self: Any, **kwargs: Any) -> dict[str, Any]:
        return {"items": [], "petAppearance": None}

    monkeypatch.setattr(type(client._state), "_check", fake_check)
    monkeypatch.setattr(type(client._state.http), "fetch_assets_for", fake_fetch_assets)
    with pytest.raises(InvalidColorSpeciesPair):
        await Neopet._fetch_assets_for(
            species=species,
            color=color,
            pose=PetPose.UNCONVERTED,
            state=client._state,
        )


def test_appearance_unknown_pose_falls_back(
    client: Client,
    assets_data: dict[str, Any],
) -> None:
    data = dict(assets_data["data"]["petAppearance"])
    data["pose"] = "SOME_NEW_POSE"
    appearance = PetAppearance(
        data=data,
        size=LayerImageSize.SIZE_600,
        state=client._state,
    )
    assert appearance.pose == "SOME_NEW_POSE"


def test_bitfield_check_zero_is_false() -> None:
    assert BitField(5).check(0) is False
    assert BitField(5).check(1) is True


def test_valid_field_rejects_empty_bytes() -> None:
    with pytest.raises(InvalidPairBytes):
        ValidField(b"")


def test_valid_field_out_of_range_raises_indexerror() -> None:
    # 1 species, 1 color, one bit byte
    field = ValidField(b"\x01\x01\x00")
    with pytest.raises(IndexError):
        field._get_bit(species_id=2, color_id=1)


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
