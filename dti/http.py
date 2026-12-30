from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any

import httpx

from .constants import (
    GRAB_ALL_APPEARANCES_FOR_COLOR,
    GRAB_ITEMS_FOR_ALT_STYLE_BY_IDS,
    GRAB_ITEMS_FOR_ALT_STYLE_BY_NAMES,
    GRAB_PET_APPEARANCE_BY_ID,
    GRAB_PET_APPEARANCE_BY_SPECIES_COLOR_POSE,
    GRAB_PET_APPEARANCE_IDS,
    GRAB_PET_APPEARANCE_WITH_ITEMS_BY_IDS,
    GRAB_PET_APPEARANCE_WITH_ITEMS_BY_NAMES,
    GRAB_PET_APPEARANCES_BY_IDS,
    GRAB_ZONES,
    OUTFIT,
    PET_ON_NEOPETS,
)
from .enums import LayerImageSize
from .errors import (
    BrokenAssetImage,
    GraphQLException,
    HTTPException,
    InvalidColorSpeciesPair,
    MissingModelData,
    MissingPetAppearance,
    NeopetNotFound,
    OutfitNotFound,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .enums import PetPose
    from .models import Color, Species
    from .types import (
        ID,
        AltStylePayload,
        FetchAllAppearancesPayload,
        FetchAssetsPayload,
        FetchedNeopetPayload,
        ItemPayload,
        OutfitPayload,
        PetAppearancePayload,
        ZonePayload,
    )

log: logging.Logger = logging.getLogger(__name__)


def _graphql_data(data: dict[Any, Any]) -> Any:
    # pull the `data` object out of a GraphQL response, raising a typed error
    # when the response carried errors instead of data.
    payload = data.get("data")
    if payload is None:
        raise GraphQLException(data.get("errors") or [])
    return payload


class _RetryingTransport(httpx.AsyncHTTPTransport):
    # httpx 0.28's AsyncHTTPTransport only forwards `retries` to the no-proxy
    # connection pool - its proxy branch builds an AsyncHTTPProxy without it, so
    # retries are silently dropped whenever a proxy is in use. Re-apply them to the
    # underlying pool, which both branches (AsyncConnectionPool and AsyncHTTPProxy)
    # support.
    def __init__(self, *, retries: int = 0, proxy=None, **kwargs) -> None:
        super().__init__(proxy=proxy, **kwargs)
        # _retries is a private httpx attribute; both pool types accept an int.
        self._pool._retries = retries  # type: ignore


class HTTPClient:
    __slots__: tuple[str, ...] = ("_client",)
    API_BASE = "https://impress-2020.openneo.net/api"
    # alt style catalog data isn't served by DTI's GraphQL API - it's a plain REST
    # endpoint on the classic impress.openneo.net Rails app.
    ALT_STYLES_BASE = "https://impress.openneo.net"

    def __init__(
        self,
        *,
        proxy: str | None = None,
        retries: int = 3,
        timeout: float = 15.0,
    ) -> None:
        # proxy and retries both go through the transport - passing `proxy=` directly
        # to AsyncClient mounts a separate proxy transport that shadows this one (and
        # is built without retries), silently dropping them.
        self._client: httpx.AsyncClient = httpx.AsyncClient(
            transport=_RetryingTransport(retries=retries, proxy=proxy),
            follow_redirects=True,
            # httpx defaults to a 5s timeout for every operation (connect/read/write/
            # pool), which is tight for callers chaining several sequential requests
            # (e.g. detecting + fetching + re-fetching an alt style) - a slow-but-fine
            # response on any one of them would otherwise raise ReadTimeout outright.
            timeout=httpx.Timeout(timeout),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Accept-Encoding": "gzip, deflate, br, zstd",
            },
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _query(
        self,
        query: str,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[Any, Any]:
        # for graphql queries
        # collapse the indentation/newlines in our query documents, they're dead weight on the wire
        payload: dict[str, Any] = {"query": " ".join(query.split())}

        # an omitted nullable variable is the same as an explicit null
        if variables:
            variables = {k: v for k, v in variables.items() if v is not None}
        if variables:
            payload["variables"] = variables

        try:
            response = await self._client.post(
                f"{self.API_BASE}/graphql",
                json=payload,
                **kwargs,
            )
        except httpx.HTTPError as e:
            raise HTTPException(e) from e

        try:
            body = response.json()
        except json.decoder.JSONDecodeError as e:
            raise HTTPException(response, e) from e

        # a non-2xx is an HTTP-level failure; surface it as a typed error instead
        # of handing the error body back for callers to KeyError on.
        if not response.is_success:
            errors = body.get("errors") if isinstance(body, dict) else None
            if errors:
                raise GraphQLException(errors)
            raise HTTPException(response)

        return body

    async def _fetch_valid_pet_poses(self) -> bytes:
        return await self._fetch_binary_data(f"{self.API_BASE}/validPetPoses")

    async def _fetch_binary_data(self, url: str) -> bytes:
        response = await self._client.get(url)

        if not response.is_success:
            # a dead layer image / failed render returns an error page, and letting
            # that through just crashes much later (e.g. PIL failing to parse HTML),
            # far from the actual cause - fail here, with a typed error instead.
            raise BrokenAssetImage(
                f"Failed to fetch asset image from {url!r}: "
                f"{response.status_code} {response.reason_phrase}",
            )

        return response.read()

    async def fetch_appearance_by_id(
        self,
        *,
        id: int,
        size: LayerImageSize = LayerImageSize.SIZE_600,
    ) -> PetAppearancePayload:
        data = await self._query(
            GRAB_PET_APPEARANCE_BY_ID,
            variables={"appearanceId": str(id), "size": str(size)},
        )

        appearance_data = _graphql_data(data)["petAppearanceById"]

        if appearance_data is None:
            raise MissingPetAppearance(f"Pet Appearance ID: {id} not found.")

        return appearance_data

    async def fetch_appearance(
        self,
        *,
        species: Species,
        color: Color,
        pose: PetPose,
        size: LayerImageSize = LayerImageSize.SIZE_600,
    ) -> PetAppearancePayload:
        data = await self._query(
            GRAB_PET_APPEARANCE_BY_SPECIES_COLOR_POSE,
            variables={
                "speciesId": species.id,
                "colorId": color.id,
                "size": str(size),
                "pose": str(pose),
            },
        )

        appearance = _graphql_data(data)["petAppearance"]
        if appearance is None:
            raise MissingPetAppearance(
                f'Pet Appearance <"{species.id}-{color.id}-{pose.name}"> does not exist.',
            )
        return appearance

    async def fetch_appearances(
        self,
        *,
        species: Species,
        color: Color,
        size: LayerImageSize = LayerImageSize.SIZE_600,
    ) -> list[PetAppearancePayload]:
        data = await self._query(
            GRAB_PET_APPEARANCES_BY_IDS,
            variables={"speciesId": species.id, "colorId": color.id, "size": str(size)},
        )

        return _graphql_data(data)["petAppearances"]

    async def fetch_outfit(self, *, id: int, size: LayerImageSize) -> OutfitPayload:
        data = await self._query(OUTFIT, variables={"outfitId": id, "size": str(size)})

        outfit_data = _graphql_data(data)["outfit"]

        if outfit_data is None:
            raise OutfitNotFound(f"Outfit (ID: {id}) not found.")

        return outfit_data

    async def fetch_all_zones(self) -> list[ZonePayload]:
        zone_data = await self._query(GRAB_ZONES)
        return _graphql_data(zone_data)["allZones"]

    async def fetch_neopet_by_name(
        self,
        name: str,
        size: LayerImageSize = LayerImageSize.SIZE_600,
    ) -> FetchedNeopetPayload:
        data = await self._query(
            query=PET_ON_NEOPETS,
            variables={"petName": name, "size": str(size)},
        )

        # the API responds with an error AND with [data][petOnNeopetsDotCom] being null,
        # so let's just check the latter first
        if "data" not in data:
            # an error we were not prepared for has occurred, let's find it!
            log.critical(f"Unknown pet appearance data returned: {data!s}")
            raise NeopetNotFound(
                "An error occurred while trying to gather this pet's data.",
            )

        if errors := data.get("errors"):
            # let's tackle the known errors first...
            # errors are a list of dicts, let's loop for any we know!

            for e in errors:
                if (
                    "This pet's modeling data isn't loaded into our database yet, sorry!"
                    in e["message"]
                ):
                    raise MissingModelData(
                        "This pet's modeling data isn't loaded into DTI yet! Go model it on Classic DTI!",
                    )

            log.critical(f"Unhandled error occurred in data: {data!s}")
            raise NeopetNotFound(
                "An error occurred while trying to gather this pet's data.",
            )

        pet_on_neo = data["data"]["petOnNeopetsDotCom"]
        if pet_on_neo is None:
            raise NeopetNotFound("This pet does not seem to exist.")

        return pet_on_neo

    async def fetch_assets_for(
        self,
        *,
        species: Species,
        color: Color,
        pose: PetPose,
        item_ids: Sequence[ID] | None = None,
        item_names: Sequence[str] | None = None,
        size: LayerImageSize = LayerImageSize.SIZE_600,
    ) -> FetchAssetsPayload:
        # basically the fullest single-purpose dataset we can grab from DTI

        variables: dict[str, Any] = {
            "speciesId": species.id,
            "colorId": color.id,
            "size": str(size),
            "pose": str(pose),
        }

        if item_names:
            variables["names"] = item_names or []
            query = GRAB_PET_APPEARANCE_WITH_ITEMS_BY_NAMES
        else:
            variables["allItemIds"] = item_ids or []
            query = GRAB_PET_APPEARANCE_WITH_ITEMS_BY_IDS

        data = await self._query(query=query, variables=variables)

        if errors := data.get("errors"):
            for e in errors:
                if "it is undefined" in e.get("message", ""):
                    raise InvalidColorSpeciesPair(
                        f"According to DTI, the {species} species does not have the color {color}. If it's newly released, it must be modeled first!",
                    )
            raise GraphQLException(errors)

        return _graphql_data(data)

    async def fetch_appearance_ids(
        self,
        *,
        species: Species,
        color: Color,
    ) -> list[int]:
        data = await self._query(
            GRAB_PET_APPEARANCE_IDS,
            variables={"speciesId": species.id, "colorId": color.id},
        )

        return [
            int(appearance["id"])
            for appearance in _graphql_data(data)["petAppearances"]
        ]

    async def fetch_all_appearances_for_color(
        self,
        color: Color,
        /,
        item_ids: list[int],
        size: LayerImageSize = LayerImageSize.SIZE_600,
    ) -> FetchAllAppearancesPayload:
        data = await self._query(
            GRAB_ALL_APPEARANCES_FOR_COLOR,
            variables={
                "itemIds": item_ids,
                "preferredColorId": color.id,
                "size": str(size),
            },
        )

        return _graphql_data(data)

    async def fetch_alt_styles_for_species(
        self,
        species_id: int,
    ) -> list[AltStylePayload]:
        # this is a plain REST/JSON endpoint, not part of DTI's GraphQL API.
        try:
            response = await self._client.get(
                f"{self.ALT_STYLES_BASE}/species/{species_id}/alt-styles.json",
            )
        except httpx.HTTPError as e:
            raise HTTPException(e) from e

        if not response.is_success:
            raise HTTPException(response)

        try:
            return response.json()
        except json.decoder.JSONDecodeError as e:
            raise HTTPException(response, e) from e

    async def fetch_items_for_alt_style(
        self,
        *,
        species_id: int,
        color_id: int,
        alt_style_id: int,
        item_ids: Sequence[ID] | None = None,
        item_names: Sequence[str] | None = None,
        size: LayerImageSize = LayerImageSize.SIZE_600,
    ) -> list[ItemPayload]:
        # fits a list of items to an alt style. Alt styles don't have a queryable
        # petAppearance of their own on DTI's GraphQL API, so unlike fetch_assets_for,
        # this only ever returns items - the appearance is built locally from the
        # impress.openneo.net alt-style catalog instead (see State.get_alt_style).
        variables: dict[str, Any] = {
            "speciesId": species_id,
            "colorId": color_id,
            "altStyleId": alt_style_id,
            "size": str(size),
        }

        if item_names:
            variables["names"] = item_names or []
            query = GRAB_ITEMS_FOR_ALT_STYLE_BY_NAMES
        else:
            variables["allItemIds"] = item_ids or []
            query = GRAB_ITEMS_FOR_ALT_STYLE_BY_IDS

        data = await self._query(query=query, variables=variables)

        return _graphql_data(data)["items"]
