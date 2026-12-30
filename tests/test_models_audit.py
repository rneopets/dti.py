from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from dti.enums import LayerImageSize, PetPose
from dti.errors import InvalidColorSpeciesPair
from dti.models import Neopet, PetAppearance

if TYPE_CHECKING:
    from dti import Client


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
