from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from dti.iterators import ItemSearchNames


@pytest.mark.asyncio()
async def test_item_search_names_yields_none_for_missing() -> None:
    async def fake_query(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        return {"data": {"itemsByName": None}}

    state = SimpleNamespace(http=SimpleNamespace(_query=fake_query))
    search = ItemSearchNames(names=["nope"], state=state)  # type: ignore[arg-type]
    assert await search.flatten() == [None]
