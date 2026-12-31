from __future__ import annotations

from enum import Enum, auto
from typing import TYPE_CHECKING, Any, TypeVar, cast

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Self

__all__: tuple[str, ...] = (
    "AppearanceLayerKnownGlitch",
    "AppearanceLayerType",
    "ItemKind",
    "LayerImageSize",
    "PetPose",
    "try_enum",
)


class _DTIEnum(Enum):
    # the enum machinery calls this on the class itself, so it takes no `self`;
    # the ignore is for the resulting signature mismatch with Enum's stub.
    def _generate_next_value_(  # type: ignore
        name: str,
        start: int,
        count: int,
        last_values: list[str],
    ) -> str:
        return name

    @classmethod
    def _missing_(cls, value: Any) -> Self:
        return cls[value]

    def __str__(self) -> str:
        return self.name

    def __int__(self) -> int:
        return int(self.value)


class ItemKind(_DTIEnum):
    NC = auto()
    NP = auto()
    PB = auto()


class LayerImageSize(_DTIEnum):
    """Represents the desired render size of a customization, in pixels."""

    SIZE_600 = auto()
    SIZE_300 = auto()
    SIZE_150 = auto()


class AppearanceLayerType(_DTIEnum):
    """Represents the type of appearance layer, whether it's for a pet or an item."""

    BIOLOGY = auto()
    OBJECT = auto()


class PetPose(int, _DTIEnum):
    """Represents a single pet pose. Each pose has an associated power-of-two value to easily
    create :class:`BitField` objects. This object acts like an :class:`int`.
    """

    HAPPY_MASC = 1
    SAD_MASC = 2
    SICK_MASC = 4
    HAPPY_FEM = 8
    SAD_FEM = 16
    SICK_FEM = 32
    UNCONVERTED = 64
    UNKNOWN = 128

    ALL_FEM = SICK_FEM | SAD_FEM | HAPPY_FEM
    ALL_MASC = SICK_MASC | SAD_MASC | HAPPY_MASC
    ALL_HAPPY = HAPPY_FEM | HAPPY_MASC
    ALL_SAD = SAD_FEM | SAD_MASC
    ALL_SICK = SICK_FEM | SICK_MASC


class AppearanceLayerKnownGlitch(Enum):
    OFFICIAL_SWF_IS_INCORRECT = "OFFICIAL_SWF_IS_INCORRECT"
    OFFICIAL_SVG_IS_INCORRECT = "OFFICIAL_SVG_IS_INCORRECT"
    OFFICIAL_MOVIE_IS_INCORRECT = "OFFICIAL_MOVIE_IS_INCORRECT"
    DISPLAYS_INCORRECTLY_BUT_CAUSE_UNKNOWN = "DISPLAYS_INCORRECTLY_BUT_CAUSE_UNKNOWN"
    OFFICIAL_BODY_ID_IS_INCORRECT = "OFFICIAL_BODY_ID_IS_INCORRECT"
    REQUIRES_OTHER_BODY_SPECIFIC_ASSETS = "REQUIRES_OTHER_BODY_SPECIFIC_ASSETS"


T = TypeVar("T")


def try_enum(cls: type[T], val: Any) -> T | Any:
    """Attempts to construct an enum member from ``val``, falling back to the raw value.

    The fallback is what makes this "try": when DTI ships a new enum member we
    haven't defined yet, we don't want to hard-crash - we just pass the raw value
    through so callers can still render/report it.

    Note that different enum base classes fail in different ways for an unknown
    value, so we have to catch all of them:

    - a plain :class:`enum.Enum` raises ``ValueError``
    - :class:`_DTIEnum` overrides ``_missing_`` to do a name lookup (``cls[value]``),
      which raises ``KeyError``

    Catching only one of these (as an earlier version did with ``TypeError``, which
    neither path raises) silently defeats the whole fallback.
    """
    try:
        return cast("Callable[[Any], T]", cls)(val)
    except (TypeError, ValueError, KeyError):
        return val
