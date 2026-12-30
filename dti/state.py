from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING, Any, Self, TypeVar

from .constants import ALL_SPECIES_AND_COLORS
from .errors import InvalidPairBytes
from .http import HTTPClient

__all__: tuple[str, ...] = ("ValidField",)

if TYPE_CHECKING:
    from .enums import PetPose
    from .models import AltStyle, Color, Species, Zone

    T = TypeVar("T", Color, Species)
else:
    T = TypeVar("T")

S = TypeVar("S", bound="State")


class _NameDict(dict[str | int, T]):
    # this is only to be used by DTIState
    # for the sole purpose of easily searching colors/species by name
    # that said, we're throwing away any error prevention outside of these rules

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        # secondary index: lowercased name -> value, for O(1) name lookups
        self._name_index: dict[str, T] = {v.name.lower(): v for v in self.values()}

    def _reindex(self) -> None:
        self._name_index = {v.name.lower(): v for v in self.values()}

    def __setitem__(self, key: str | int, value: T) -> None:
        super().__setitem__(key, value)
        self._name_index[value.name.lower()] = value

    def __delitem__(self, key: str | int) -> None:
        value = dict.__getitem__(self, key)
        self._name_index.pop(value.name.lower(), None)
        super().__delitem__(key)

    def clear(self) -> None:
        super().clear()
        self._name_index.clear()

    def __getitem__(self, key: str | int) -> T:
        # lowercase to make it less annoying to search
        search_key = str(key).lower()
        try:
            # this is the normal __getitem__ behavior
            return dict.__getitem__(self, search_key)
        except KeyError:
            pass
        # O(1) name lookup via secondary index
        try:
            return self._name_index[search_key]
        except KeyError:
            raise KeyError(key) from None

    def get(self, key: object, default: Any = None, /) -> Any:
        # dict.get would bypass the name index, so do the lookup here. key is
        # typed `object` to stay compatible with dict.get's signature.
        search_key = str(key).lower()
        try:
            return dict.__getitem__(self, search_key)
        except KeyError:
            pass
        try:
            return self._name_index[search_key]
        except KeyError:
            return default

    def update(self, *args: Any, **kwargs: Any) -> None:
        # dict.update would bypass __setitem__, so rebuild the index afterwards
        super().update(*args, **kwargs)
        self._reindex()


class BitField(int):
    """Represents the bit field of a color+species combo. This number holds the data of whether
    or not the associated color+species has specific :class:`PetPose`s. The poses each have a
    power-of-two value, which are bitwise OR'd together to make this object's value.
    """

    __slots__: tuple[()] = ()

    def check(self, pose: PetPose | int) -> bool:
        """:class:`bool`: Returns whether or not this bit field contains the supplied pose."""
        return bool(pose) and (self & pose) == pose

    @property
    def happy_masc(self) -> bool:
        """:class:`bool`: Returns whether or not this bit field contains the HAPPY_MASC pose."""
        return (self & 1) == 1

    @property
    def sad_masc(self) -> bool:
        """:class:`bool`: Returns whether or not this bit field contains the SAD_MASC pose."""
        return (self & 2) == 2

    @property
    def sick_masc(self) -> bool:
        """:class:`bool`: Returns whether or not this bit field contains the SICK_MASC pose."""
        return (self & 4) == 4

    @property
    def happy_fem(self) -> bool:
        """:class:`bool`: Returns whether or not this bit field contains the HAPPY_FEM pose."""
        return (self & 8) == 8

    @property
    def sad_fem(self) -> bool:
        """:class:`bool`: Returns whether or not this bit field contains the SAD_FEM pose."""
        return (self & 16) == 16

    @property
    def sick_fem(self) -> bool:
        """:class:`bool`: Returns whether or not this bit field contains the SICK_FEM pose."""
        return (self & 32) == 32

    @property
    def valid_poses(self) -> bool:
        """:class:`bool`: Returns whether or not this bit field contains all valid poses, ignoring unconverted."""
        return (self & 63) == 63

    @property
    def unconverted(self) -> bool:
        """:class:`bool`: Returns whether or not this bit field contains the UNCONVERTED pose."""
        return (self & 64) == 64

    @property
    def unknown(self) -> bool:
        """:class:`bool`: Returns whether or not this bit field contains the UNKNOWN pose."""
        return (self & 128) == 128


class ValidField:
    """Represents the internal bitfield of species + color combinations.
    This class is exposed to the library for monkeypatching data in. (Not recommended)
    """

    __slots__: tuple[str, ...] = ("_data",)
    _data: bytes

    def __init__(self, data: bytes | None = None) -> None:
        if data is None:
            self._data = b""
            return

        # this pops them off the data table so we can cleanly search later :)
        self._data = data

        # this next if statement makes sure the above data is correct
        if len(data) < 2 or self.species_count * self.color_count != len(self.data):
            raise InvalidPairBytes("Invalid Pet-Pose bit table")

    @property
    def full_data(self) -> bytes:
        """The full data blob, it's a binary mess. The first byte is the amount of species, and the second byte is the amount of colors."""
        return self._data

    @property
    def species_count(self) -> int:
        """The amount of species in this data blob."""
        return self._data[0]

    @property
    def color_count(self) -> int:
        """The amount of colors in this data blob."""
        return self._data[1]

    @property
    def data(self) -> bytes:
        """The full blob, without the species/color counts."""
        return self._data[2:]

    def _get_bit(self, species_id: int, color_id: int) -> BitField:
        species_id -= 1
        color_id -= 1
        index = species_id * self.color_count + color_id
        if not 0 <= index < len(self.data):
            raise IndexError(
                f"species/color {species_id + 1}/{color_id + 1} out of range for the bit table",
            )
        return BitField(self.data[index])

    def _check(
        self,
        *,
        species_id: int,
        color_id: int,
        pose: PetPose | None = None,
    ) -> bool:
        bit: BitField = self._get_bit(species_id, color_id)

        if pose is None:
            return bit > 0

        return bit.check(pose)

    def __len__(self) -> int:
        """:class:`int`: Returns the amount of valid color/species combinations."""
        return sum(bit > 0 for bit in self.data)


class State:
    __slots__: tuple[str, ...] = (
        "_alt_styles",
        "_cache_timeout",
        "_cached",
        "_colors",
        "_last_update",
        "_lock",
        "_species",
        "_update_lock",
        "_valid_pairs",
        "_zones",
        "http",
    )

    def __init__(
        self,
        cache_timeout: int | None = None,
        proxy: str | None = None,
        retries: int = 3,
        timeout: float = 15.0,
    ) -> None:
        # colors and species below are accessed by the string version of their ID AND/OR lower-cased names
        # alternatively you can list them out by doing self._colors.values()
        self._colors: dict[str | int, Color] = _NameDict()
        self._species: dict[str | int, Species] = _NameDict()
        self._zones: list[Zone] | None = None
        # alt styles are cached lazily, per species, since they're not part of the
        # species/color/valid-pairs refresh cycle (they live on a separate REST endpoint)
        self._alt_styles: dict[int, dict[int, AltStyle]] = {}
        self._cached: bool = False
        self._last_update: float = 0.0

        # 1h by default, 10s minimum to be kind to the API
        cache_timeout = cache_timeout or 3600
        cache_timeout = max(cache_timeout, 10)
        self._cache_timeout = cache_timeout

        # _valid_pairs is (going to be) a bit array field of sorts.
        self._valid_pairs = ValidField()

        # this lock is so only one thing accesses the state at a time between checking if updates are needed + updating
        self._lock = asyncio.Lock()

        # this lock is so updating only happens once at a time, since it can be manually called
        self._update_lock = asyncio.Lock()

        self.http: HTTPClient = HTTPClient(
            proxy=proxy,
            retries=retries,
            timeout=timeout,
        )

    async def _lock_and_update(self) -> None:
        async with self._lock:
            await self._update()

    async def _fetch_species_and_color(
        self,
    ) -> tuple[dict[str | int, Color], dict[str | int, Species]]:
        # local import to avoid a circular dependency at module load time
        from .models import Color, Species

        data = await self.http._query(query=ALL_SPECIES_AND_COLORS)
        data = data["data"]

        colors: dict[str | int, Color] = _NameDict(
            {color["id"]: Color(data=color, state=self) for color in data["allColors"]},
        )

        species: dict[str | int, Species] = _NameDict(
            {s["id"]: Species(data=s, state=self) for s in data["allSpecies"]},
        )

        return colors, species

    @property
    def is_cached(self) -> bool:
        return self._cached

    @property
    def last_update(self) -> float:
        return self._last_update

    @property
    def is_outdated(self) -> bool:
        if self._cached is False:
            return True
        return self._last_update < time.monotonic() - self._cache_timeout

    async def _get_species(self, species: int | str) -> Species | None:
        await self._update()
        async with self._lock:
            return self._species.get(species)

    async def _get_color(self, color: int | str) -> Color | None:
        await self._update()
        async with self._lock:
            return self._colors.get(color)

    async def _get_bit(self, *, species_id: int, color_id: int) -> BitField:
        await self._update()
        async with self._lock:
            return self._valid_pairs._get_bit(species_id=species_id, color_id=color_id)

    async def _check(
        self,
        *,
        species_id: int,
        color_id: int,
        pose: PetPose | None = None,
    ) -> bool:
        await self._update()
        async with self._lock:
            return self._valid_pairs._check(
                species_id=species_id,
                color_id=color_id,
                pose=pose,
            )

    async def aclose(self) -> None:
        await self.http.aclose()

    async def _update(self, force: bool = False) -> Self:
        async with self._update_lock:
            # forces cache, if outdated
            if not force and not self.is_outdated:
                return self

            # build everything before touching the current cache, then swap the
            # whole set in together - clearing + repopulating (as this used to do)
            # would leave a window where concurrent readers see a half-populated
            # cache and fail with spurious InvalidSpecies/Color. Building first also
            # means a failed fetch leaves the old cache fully intact.
            valid_pairs = ValidField(await self.http._fetch_valid_pet_poses())
            colors, species = await self._fetch_species_and_color()

            self._valid_pairs = valid_pairs
            self._colors = colors
            self._species = species
            self._zones = None

            self._cached = True
            self._last_update = time.monotonic()
            return self

    async def _get_zones(self) -> list[Zone]:
        # check under the lock, but fetch outside it - otherwise the first zone
        # request blocks every other cache access for the whole round-trip.
        async with self._lock:
            cached = self._zones

        if cached is not None:
            return cached

        from .models import Zone

        zone_data = await self.http.fetch_all_zones()
        zones = [Zone(data=zone) for zone in zone_data]

        async with self._lock:
            if self._zones is None:
                self._zones = zones
            return self._zones

    async def _ensure_alt_styles_cached(self, species_id: int) -> dict[int, AltStyle]:
        # check/insert under the lock, but do the network fetch *outside* of it - otherwise
        # the first styled-pet request for a species blocks every other cache access
        # (species/color/bit lookups) for the whole REST round-trip. Two concurrent
        # first-time callers may both fetch; that's acceptable for a rare, cached call.
        async with self._lock:
            cached = self._alt_styles.get(species_id)

        if cached is not None:
            return cached

        from .models import AltStyle

        data = await self.http.fetch_alt_styles_for_species(species_id)
        styles: dict[int, AltStyle] = {
            int(entry["id"]): AltStyle(state=self, data=entry) for entry in data
        }

        async with self._lock:
            # another caller may have filled it while we were fetching - keep the existing one
            return self._alt_styles.setdefault(species_id, styles)

    async def get_alt_style(
        self,
        *,
        species_id: int,
        alt_style_id: int,
    ) -> AltStyle | None:
        """|coro|

        Returns the :class:`AltStyle` for the given species + alt style ID combo, fetching
        and caching that species' alt style catalog from impress.openneo.net if it isn't
        cached yet. Returns None if no such alt style exists for that species.
        """
        # ensure species/color names are cached, since AltStyle needs them to build its appearance
        await self._lock_and_update()
        styles = await self._ensure_alt_styles_cached(species_id)
        return styles.get(int(alt_style_id))

    async def get_alt_styles_for_species(self, *, species_id: int) -> list[AltStyle]:
        """|coro|

        Returns every :class:`AltStyle` available for the given species, fetching and
        caching that species' alt style catalog from impress.openneo.net if it isn't
        cached yet. Returns an empty list if the species has no alt styles.
        """
        await self._lock_and_update()
        styles = await self._ensure_alt_styles_cached(species_id)
        return list(styles.values())
