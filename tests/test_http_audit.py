from __future__ import annotations

from typing import TYPE_CHECKING, Any

import httpx
import pytest

from dti.enums import LayerImageSize
from dti.errors import GraphQLException, HTTPException

if TYPE_CHECKING:
    from dti import Client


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
