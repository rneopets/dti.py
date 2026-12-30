from __future__ import annotations

import pytest

from dti.errors import InvalidPairBytes
from dti.state import BitField, ValidField, _NameDict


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
