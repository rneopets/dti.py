from __future__ import annotations

import copy
import random
from collections import defaultdict
from typing import TYPE_CHECKING

from dti.constants import CLOSEST_POSES_IN_ORDER

from .enums import ItemKind, LayerImageSize, PetPose
from .errors import (
    InvalidColor,
    InvalidColorSpeciesPair,
    InvalidSpecies,
    NoIteratorsFound,
)
from .iterators import (
    DTISearch,
    ItemIDSearch,
    ItemSearch,
    ItemSearchNames,
    ItemSearchToFit,
)
from .models import AltStyle, Color, Item, Neopet, Outfit, PetAppearance, Species, Zone
from .state import BitField, State

if TYPE_CHECKING:
    from typing import Self

    from dti.types import (
        CanonicalAppearancePayload,
        FetchAllAppearancesPayload,
        ItemAllAppearancesPayload,
        ItemAppearancePayload,
        OutfitPayload,
        PetAppearancePayload,
    )


__all__: tuple[str, ...] = ("Client",)


class Client:
    """Represents a client connection that connects to DTI.
    This class is used to interact with the DTI GraphQL API.

    Parameters
    ----------
    cache_timeout: Optional[:class:`int`]
        The amount of time, in seconds, to reload the internal cache. It's updated as-needed after this amount of time.
        Default = 3600 (1 hour).
    proxy: Optional[:class:`str`]
        Proxy URL. If you have credentials, pass them in like so: "http://username:password@localhost:8030"
    retries: :class:`int`
        How many times to retry a failed request at the transport level. Default = 3.
    timeout: :class:`float`
        Per-operation HTTP timeout in seconds. Default = 15.0.

    """

    __slots__: tuple[str, ...] = ("_state",)

    def __init__(
        self,
        cache_timeout: int | None = None,
        proxy: str | None = None,
        retries: int = 3,
        timeout: float = 15.0,
    ) -> None:
        self._state = State(
            cache_timeout=cache_timeout,
            proxy=proxy,
            retries=retries,
            timeout=timeout,
        )

    async def close(self) -> None:
        """|coro|

        Closes the underlying HTTP client, releasing any open connections.
        """
        await self._state.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def invalidate(self) -> None:
        """|coro|

        A way to force the internal cache to update.
        """
        await self._state._update(force=True)  # type: ignore
        self._state._alt_styles.clear()

    async def all_species(self) -> list[Species]:
        """|coro|

        List[:class:`Species`]: Returns a list of all species.
        """
        await self._state._lock_and_update()  # type: ignore
        return list(self._state._species.values())  # type: ignore

    async def all_colors(self) -> list[Color]:
        """|coro|

        List[:class:`Color`]: Returns a list of all colors.
        """
        await self._state._lock_and_update()  # type: ignore
        return list(self._state._colors.values())  # type: ignore

    async def get_species(self, name_or_id: int | str, /) -> Species:
        """|coro|

        Parameters
        ----------
        name_or_id: Union[:class:`int`, :class:`str`]
            The name, or ID of the desired Species. Case-insensitive.

        Raises
        ------
        ~dti.InvalidSpecies
            The species does not exist.

        Returns
        -------
        :class:`Species`: Returns a species by name or ID.

        """
        await self._state._lock_and_update()  # type: ignore
        species: Species | None = self._state._species.get(name_or_id)  # type: ignore
        if species is None:
            raise InvalidSpecies
        return species

    async def get_color(self, name_or_id: int | str, /) -> Color:
        """|coro|

        Parameters
        ----------
        name_or_id: Union[:class:`int`, :class:`str`]
            The name, or ID of the desired Color. Case-insensitive.

        Raises
        ------
        ~dti.InvalidColor
            The color does not exist.

        Returns
        -------
        :class:`Color`: Returns a color by name or ID.

        """
        await self._state._lock_and_update()  # type: ignore
        color: Color | None = self._state._colors.get(name_or_id)  # type: ignore
        if color is None:
            raise InvalidColor
        return color

    async def _ensure_species(self, species: int | str | Species, /) -> Species:
        if isinstance(species, Species):
            return species
        return await self.get_species(species)

    async def _ensure_color(self, color: int | str | Color, /) -> Color:
        if isinstance(color, Color):
            return color
        return await self.get_color(color)

    async def get_bit(
        self,
        *,
        species: int | str | Species,
        color: int | str | Color,
    ) -> BitField:
        """|coro|

        The integer returned from this function represents the currently available pet poses
        for the given species/color combo. While it is the fastest way to check if
        this species/color combo exists, it is definitely not the most straightforward.
        You should query this value by simply using the `check` function.

        Parameters
        ----------
        species: Union[:class:`int`, :class:`str`, :class:`Species`]
            The name, or ID, or Species object of the desired Species. Case-insensitive.
        color: Union[:class:`int`, :class:`str`, :class:`Color`]
            The name, or ID, or Color object of the desired Color. Case-insensitive.

        Raises
        ------
        ~dti.InvalidColor
            The color does not exist.
        ~dti.InvalidSpecies
            The species does not exist.

        Returns
        -------
        :class:`BitField`: Returns the bit array field for a given pet species/color.

        """
        species = await self._ensure_species(species)
        color = await self._ensure_color(color)

        return await self._state._get_bit(species_id=species.id, color_id=color.id)  # type: ignore

    async def check(
        self,
        *,
        species: int | str | Species,
        color: int | str | Color,
        pose: PetPose | None = None,
    ) -> bool:
        """|coro|

        A convenience function to get a boolean of a species/color/pose combo existing.

        Parameters
        ----------
        species: Union[:class:`int`, :class:`str`, :class:`Species`]
            The name, or ID, or Species object of the desired Species. Case-insensitive.
        color: Union[:class:`int`, :class:`str`, :class:`Color`]
            The name, or ID, or Color object of the desired Color. Case-insensitive.
        pose: Optional[:class:`PetPose`]
            The desired pet pose. If this value is `None`, this function just checks if the species/color combo exists.

        Raises
        ------
        ~dti.InvalidColor
            The color does not exist.
        ~dti.InvalidSpecies
            The species does not exist.

        Returns
        -------
        :class:`bool`: Whether or not this species/color/pose combo exists.

        """
        species = await self._ensure_species(species)
        color = await self._ensure_color(color)

        return await self._state._check(  # type: ignore
            species_id=species.id,
            color_id=color.id,
            pose=pose,
        )

    async def fetch_neopet(
        self,
        *,
        species: int | str | Species,
        color: int | str | Color,
        item_names: list[str] | None = None,
        item_ids: list[int] | None = None,
        pose: PetPose | None = None,
        size: LayerImageSize = LayerImageSize.SIZE_600,
    ) -> Neopet:
        """|coro|

        This function practically creates a DTI outfit directly, by giving the parameters of
        exactly what you want on the pet and how you want it rendered.

        Parameters
        ----------
        species: Union[:class:`int`, :class:`str`, :class:`Species`]
            The name, or ID, or Species object of the desired Species. Case-insensitive.
        color: Union[:class:`int`, :class:`str`, :class:`Color`]
            The name, or ID, or Color object of the desired Color. Case-insensitive.
        item_names: Optional[List[:class:`str`]]
            A list of item names to search for + add to the items of the Neopet.
        item_ids: Optional[List[:class:`int`]]
            A list of item IDs to search for + add to the items of the Neopet.
        pose: Optional[:class:`PetPose`]
            The desired pet pose for the render. If one is not supplied, it may be chosen at random.
        size: :class:`LayerImageSize`
            The desired size for the render. Defaults to `LayerImageSize.SIZE_600`.

        Raises
        ------
        ~dti.InvalidColor
            The color does not exist.
        ~dti.InvalidSpecies
            The species does not exist.
        ~dti.InvalidColorSpeciesPair
            This species/color/pose combo does not exist, according to DTI.

        Returns
        -------
        :class:`Neopet`
            The Neopet with the options applied to it.

        """
        species = await self._ensure_species(species)
        color = await self._ensure_color(color)

        if pose is None:
            ideal_pose = random.choice([PetPose.HAPPY_FEM, PetPose.HAPPY_MASC])
            for possible_pose in CLOSEST_POSES_IN_ORDER[ideal_pose]:
                valid = await self.check(
                    species=species,
                    color=color,
                    pose=possible_pose,
                )
                if valid:
                    pose = possible_pose
                    break

        if pose is None:
            # if we get this far and pose is None, it *has to be* user error
            raise InvalidColorSpeciesPair("Invalid Species/Color/Pose provided")

        return await Neopet._fetch_assets_for(  # type: ignore
            species=species,
            color=color,
            item_names=item_names,
            item_ids=item_ids,
            size=size,
            pose=pose,
            state=self._state,
        )

    async def fetch_neopet_by_name(
        self,
        pet_name: str,
        /,
        size: LayerImageSize = LayerImageSize.SIZE_600,
    ) -> Neopet:
        """|coro|

        Creates a :class:`Neopet` using the name of a real Neopet.

        Parameters
        ----------
        pet_name: :class:`str`
            The name of the pet you'd like to find.
        size: :class:`LayerImageSize`
            The desired size for the render. Defaults to `LayerImageSize.SIZE_600`.

        Raises
        ------
        ~dti.NeopetNotFound
            The Neopet is not found on Neopets.
        ~dti.GlitchedNeopet
            The Neopet is glitched, but exists.

        Returns
        -------
        :class:`Neopet`
            The corresponding Neopet that matches the name provided.

        """

        return await Neopet._fetch_by_name(  # type: ignore
            pet_name=pet_name,
            size=size,
            state=self._state,
        )

    async def fetch_neopet_alt_style(
        self,
        *,
        species_id: int,
        alt_style_id: int,
        item_names: list[str] | None = None,
        item_ids: list[int] | None = None,
        name: str | None = None,
        size: LayerImageSize = LayerImageSize.SIZE_600,
    ) -> Neopet:
        """|coro|

        Creates a :class:`Neopet` from an alt style ("NC Style"/"token") directly, given
        a species ID and an alt style ID.

        Unlike :meth:`fetch_neopet_by_name`, this does not - and cannot - detect whether
        a live, named pet currently has an alt style active. DTI's GraphQL API has no way
        to know that, since alt style catalog data lives on a separate
        impress.openneo.net endpoint rather than DTI's own database. Detecting that a
        named pet has an active alt style (and which one) is the caller's
        responsibility; this method is for building the resulting appearance once you
        already know the species ID and alt style ID.

        If `name` is supplied, it's used to look up the pet's real color from
        Neopets.com (the same way :meth:`fetch_neopet_by_name` does), so `Neopet.color`
        reflects the pet's actual color rather than the alt style's own associated
        color. If omitted, `Neopet.color` falls back to the alt style's own color,
        which may not match any specific pet.

        Parameters
        ----------
        species_id: :class:`int`
            The species ID this alt style applies to.
        alt_style_id: :class:`int`
            The alt style ID.
        item_names: Optional[List[:class:`str`]]
            A list of item names to search for + add to the items of the Neopet. Only
            `body_id = 0` items are actually compatible with alt styles.
        item_ids: Optional[List[:class:`int`]]
            A list of item IDs to search for + add to the items of the Neopet. Only
            `body_id = 0` items are actually compatible with alt styles.
        name: Optional[:class:`str`]
            The name of the Neopet, if one is supplied. Also used to look up the pet's
            real color from Neopets.com, see above.
        size: :class:`LayerImageSize`
            The desired size for the render. Defaults to `LayerImageSize.SIZE_600`.

        Raises
        ------
        ~dti.InvalidAltStyle
            The alt style ID does not exist for the given species.
        ~dti.NeopetNotFound
            `name` was supplied, but the Neopet is not found on Neopets.
        ~dti.GlitchedNeopet
            `name` was supplied, but the Neopet is glitched.

        Returns
        -------
        :class:`Neopet`
            The Neopet with the alt style applied.

        """
        return await Neopet._fetch_alt_style_for(  # type: ignore
            state=self._state,
            species_id=species_id,
            alt_style_id=alt_style_id,
            item_ids=item_ids,
            item_names=item_names,
            size=size,
            name=name,
        )

    async def fetch_alt_styles(
        self,
        species: int | str | Species,
        /,
    ) -> list[AltStyle]:
        """|coro|

        Fetches every alt style ("NC Style"/token) available for a species.

        Parameters
        ----------
        species: Union[:class:`int`, :class:`str`, :class:`Species`]
            The name, or ID, or Species object of the desired Species. Case-insensitive.

        Raises
        ------
        ~dti.InvalidSpecies
            The species does not exist.

        Returns
        -------
        List[:class:`AltStyle`]
            All alt styles for this species. Can be empty.

        """
        species = await self._ensure_species(species)
        return await self._state.get_alt_styles_for_species(  # type: ignore
            species_id=species.id,
        )

    async def fetch_outfit(
        self,
        outfit_id: int,
        /,
        size: LayerImageSize = LayerImageSize.SIZE_600,
    ) -> Outfit:
        """|coro|

        This function grabs an outfit from DTI by ID.

        Parameters
        ----------
        outfit_id: :class:`int`
            The outfit ID of the outfit on DTI.
        size: :class:`LayerImageSize`
            The desired size for the render. Defaults to `LayerImageSize.SIZE_600`.

        Raises
        ------
        ~dti.OutfitNotFound
            The Outfit is not found on DTI.

        Returns
        -------
        :class:`Outfit`
            The corresponding outfit that matches the ID.

        """
        await self._state._lock_and_update()  # type: ignore

        data: OutfitPayload = await self._state.http.fetch_outfit(
            id=outfit_id,
            size=size,
        )

        return Outfit(data=data, size=size, state=self._state)

    def search(
        self,
        *,
        query: str | None = None,
        item_name: str | None = None,
        item_names: list[str] | None = None,
        item_kind: ItemKind | None = None,
        species_id: int | None = None,
        color_id: int | None = None,
        alt_style_id: int | None = None,
        item_ids: list[int] | None = None,
        per_page: int | None = None,
        size: LayerImageSize = LayerImageSize.SIZE_600,
    ) -> DTISearch:
        """
        This is a one-size-fits-most search function. Most of the parameters cannot be mixed and matched.

        Parameters
        ----------
        query: Optional[:class:`str`]
            A search query just as you'd type into the search bar on DTI.
        species_id: Optional[:class:`int`]
            The ID of the species you're trying to find items for. Only used when `query` is supplied. If so, this is mandatory.
        color_id: Optional[:class:`int`]
            The ID of the color you're trying to find items for. Only used when `query` is supplied. If so, this is mandatory.
        alt_style_id: Optional[:class:`int`]
            The ID of an active alt style, if searching for items that fit a pet wearing
            one. Only used when `query` is supplied alongside `species_id`/`color_id`.
            Since alt styles completely replace a pet's normal layers, only
            `body_id = 0` items will actually be compatible.
        item_kind: Optional[:class:`ItemKind`]
            The desired kind of item you're trying to find. Can significantly reduce your search query.
        per_page: Optional[:class:`int`]
            The desired amount of items per results-page. Defaults to 30. Only used when `query` is supplied. Paginated searches also expose `total`, `num_pages` and `fetch_page`.
        item_name: Optional[:class:`str`]
            The name of one item to search for. Case sensitive, and must be an exact search. Invalid results will be `None`.
        item_names: Optional[List[:class:`str`]]
            A list of item names to search for. Case sensitive, and must be an exact search. Invalid results will be `None`.
        item_ids: Optional[List[:class:`int`]]
            A list of item IDs to search for + add to the items of the Neopet. ***All*** item IDs ***must*** be valid, or :class:`InvalidItemID` will be raised.
        size: :class:`LayerImageSize`
            The desired size for the render. Defaults to `LayerImageSize.SIZE_600`.

        Raises
        ------
        ~dti.InvalidItemID
            An invalid item ID was passed to `item_ids`.
        ValueError
            Conflicting parameters were combined (e.g. `query` with
            `item_name`/`item_names` or `item_ids`), `query` was given with
            only one of `species_id`/`color_id`, or `per_page` was not
            positive.

        Returns
        -------
        :class:`.DTISearch`: The async Search iterator

        """
        _names: list[str] = []

        if item_name:
            _names.append(item_name)

        if item_names:
            _names.extend(item_names)

        if per_page is None:
            per_page = 30
        elif per_page <= 0:
            raise ValueError("per_page must be a positive integer")

        has_query = query is not None
        has_names = bool(_names)
        has_ids = bool(item_ids)

        if has_query and has_names:
            raise ValueError("cannot combine query with item_name/item_names")
        if has_query and has_ids:
            raise ValueError("cannot combine query with item_ids")
        if has_query and (species_id is None) != (color_id is None):
            raise ValueError("query with species_id requires color_id, and vice versa")

        if has_query and species_id is not None and color_id is not None:
            searcher: DTISearch = ItemSearchToFit(
                query=query,
                species_id=species_id,
                color_id=color_id,
                alt_style_id=alt_style_id,
                size=size,
                item_kind=item_kind,
                per_page=per_page,
                state=self._state,
            )
        elif has_names:
            searcher = ItemSearchNames(names=_names, state=self._state)
        elif has_query:
            searcher = ItemSearch(
                query=query,
                item_kind=item_kind,
                per_page=per_page,
                state=self._state,
            )
        elif has_ids:
            searcher = ItemIDSearch(item_ids=item_ids, state=self._state)
        else:
            raise NoIteratorsFound(
                "None of the values provided matched a search iterator",
            )

        return searcher

    async def fetch_appearance(
        self,
        *,
        species: int | str | Species,
        color: int | str | Color,
        pose: PetPose,
        size: LayerImageSize = LayerImageSize.SIZE_600,
    ) -> PetAppearance:
        """|coro|

        Fetches the pet appearance of a provided species/color/pose.

        Parameters
        ----------
        species: Union[:class:`int`, :class:`str`, :class:`Species`]
            The name, or ID, or Species object of the desired Species. Case-insensitive.
        color: Union[:class:`int`, :class:`str`, :class:`Color`]
            The name, or ID, or Color object of the desired Color. Case-insensitive.
        pose: :class:`PetPose`
            The desired pet pose for the appearance.
        size: :class:`LayerImageSize`
            The desired size for the pet appearance image layers. Defaults to `LayerImageSize.SIZE_600`.

        Raises
        ------
        ~dti.InvalidColor
            The color does not exist.
        ~dti.InvalidSpecies
            The species does not exist.
        ~dti.InvalidColorSpeciesPair
            This species/color combo does not exist, according to DTI.
        ~dti.MissingPetAppearance
            The Pet Appearance is not found on DTI.

        Returns
        -------
        :class:`PetAppearance`
            The corresponding pet appearance.

        """
        species = await self._ensure_species(species)
        color = await self._ensure_color(color)

        valid: bool = await self.check(species=species, color=color, pose=pose)

        if not valid:
            raise InvalidColorSpeciesPair("Invalid Species/Color/Pose provided")

        data: PetAppearancePayload = await self._state.http.fetch_appearance(
            species=species,
            color=color,
            pose=pose,
            size=size,
        )

        return PetAppearance(data=data, size=size, state=self._state)

    async def fetch_appearance_by_id(
        self,
        appearance_id: int,
        /,
        size: LayerImageSize = LayerImageSize.SIZE_600,
    ) -> PetAppearance:
        """|coro|

        Fetches the pet appearance from DTI by ID, if it exists.

        Parameters
        ----------
        appearance_id: :class:`int`
            The appearance ID you'd like.
        size: :class:`LayerImageSize`
            The desired size for the pet appearance image layers. Defaults to `LayerImageSize.SIZE_600`.

        Raises
        ------
        ~dti.MissingPetAppearance
            The Pet Appearance is not found on DTI.

        Returns
        -------
        :class:`PetAppearance`
            The corresponding pet appearance.

        """
        data: PetAppearancePayload = await self._state.http.fetch_appearance_by_id(
            id=appearance_id,
            size=size,
        )

        return PetAppearance(data=data, size=size, state=self._state)

    async def fetch_appearances(
        self,
        *,
        species: int | str | Species,
        color: int | str | Color,
        size: LayerImageSize = LayerImageSize.SIZE_600,
    ) -> list[PetAppearance]:
        """|coro|

        Fetches pet appearances of a provided species/color.

        Parameters
        ----------
        species: Union[:class:`int`, :class:`str`, :class:`Species`]
            The name, or ID, or Species object of the desired Species. Case-insensitive.
        color: Union[:class:`int`, :class:`str`, :class:`Color`]
            The name, or ID, or Color object of the desired Color. Case-insensitive.
        size: :class:`LayerImageSize`
            The desired size for the pet appearance layers. Defaults to `LayerImageSize.SIZE_600`.

        Raises
        ------
        ~dti.InvalidColor
            The color does not exist.
        ~dti.InvalidSpecies
            The species does not exist.
        ~dti.InvalidColorSpeciesPair
            This species/color combo does not exist, according to DTI.

        Returns
        -------
        List[:class:`PetAppearance`]
            The list of this pet's appearances.

        """
        species = await self._ensure_species(species)
        color = await self._ensure_color(color)

        valid: bool = await self.check(species=species, color=color)

        if not valid:
            raise InvalidColorSpeciesPair("Invalid Species/Color provided")

        data: list[PetAppearancePayload] = await self._state.http.fetch_appearances(
            species=species,
            color=color,
            size=size,
        )

        return [PetAppearance(data=d, size=size, state=self._state) for d in data]

    async def fetch_all_zones(self) -> list[Zone]:
        """|coro|

        Fetches all appearance zones for a customization.

        Returns
        -------
        List[:class:`Zone`]
            A list of all Zones.

        """
        await self._state._lock_and_update()  # type: ignore[attr-defined]
        return await self._state._get_zones()  # type: ignore[attr-defined]

    async def fetch_appearance_ids(
        self,
        *,
        species: int | str | Species,
        color: int | str | Color,
    ) -> list[int]:
        """|coro|

        Fetches all appearance ids for a given species+color.

        Raises
        ------
        ~dti.InvalidColor
            The color does not exist.
        ~dti.InvalidSpecies
            The species does not exist.
        ~dti.InvalidColorSpeciesPair
            This species/color combo does not exist, according to DTI.

        Returns
        -------
        List[:class:`int`]
            A list of the pet appearance IDs.

        """
        species = await self._ensure_species(species)
        color = await self._ensure_color(color)

        valid: bool = await self.check(species=species, color=color)

        if not valid:
            raise InvalidColorSpeciesPair("Invalid Species/Color provided")

        return await self._state.http.fetch_appearance_ids(species=species, color=color)

    async def fetch_all_appearances(
        self,
        *,
        item_id: int | None = None,
        item_ids: list[int] | None = None,
        color: int | str | Color | None = None,
        size: LayerImageSize | None = None,
    ) -> list[Neopet]:
        _item_ids: list[int] = []

        if item_id is not None:
            _item_ids.append(item_id)

        if item_ids:
            _item_ids.extend(item_ids)

        if color is not None and not isinstance(color, Color):
            color = await self.get_color(color)

        if not isinstance(color, Color):
            # DTI falls back to Blue, so we will as well!
            color = await self.get_color("Blue")

        size = size or LayerImageSize.SIZE_600

        data: FetchAllAppearancesPayload = (
            await self._state.http.fetch_all_appearances_for_color(
                color,
                item_ids=_item_ids,
                size=size,
            )
        )
        color_data = data.get("color") or {}
        all_pet_appearances: list[CanonicalAppearancePayload] = (
            color_data.get("appliedToAllCompatibleSpecies") or []
        )

        all_items: list[ItemAllAppearancesPayload] = data.get("items", [])
        item_map: defaultdict[int, list[Item]] = defaultdict(list)  # bodyId, [Item]
        return_neopets: list[Neopet] = []

        for item in all_items:
            item_appearances: list[ItemAppearancePayload] = item.get("allAppearances")
            # won't be needing that in there anymore
            # the rest of this object is now just an Item
            real_item = Item(data=item, state=self._state)  # type: ignore

            for item_appearance in item_appearances:
                # the body id is the trailing segment of "item-#####-body-##"
                try:
                    body_id = int(item_appearance["id"].split("-")[-1])
                except ValueError:
                    continue
                new_item = copy.copy(real_item)
                new_item.appearance = item_appearance
                item_map[body_id].append(new_item)

        for pet_appearance in all_pet_appearances:
            appearance = PetAppearance(
                state=self._state,
                size=size,
                data=pet_appearance["canonicalAppearance"],
            )

            neopet: Neopet = await Neopet._from_appearance(  # type: ignore
                appearance,
                items=item_map[appearance.body_id],
            )

            return_neopets.append(neopet)

        return return_neopets
