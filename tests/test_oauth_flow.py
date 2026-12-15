"""``OAuthFlow`` and the token stores."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx2
import pytest

from libanaf.auth import EnvFileTokenStore, MemoryTokenStore, OAuthFlow
from libanaf.config import AuthSettings
from libanaf.exceptions import AuthorizationError, TokenStoreError

AUTH = AuthSettings(client_id="c", client_secret="s", redirect_uri="https://localhost:8000/cb")
TOKEN = {"access_token": "A", "refresh_token": "R", "token_type": "Bearer", "expires_in": 3600}


def _exchange(store: MemoryTokenStore, handler: Callable[[httpx2.Request], httpx2.Response]) -> dict[str, Any]:
    flow = OAuthFlow(AUTH, store, transport=httpx2.MockTransport(handler))
    return asyncio.run(flow.exchange_code("CODE", "STATE"))


def test_authorization_url_carries_client_state_and_jwt_flag() -> None:
    url, state = OAuthFlow(AUTH, MemoryTokenStore()).authorization_url()

    query = parse_qs(urlparse(url).query)
    assert url.startswith(AUTH.auth_url)
    assert query["client_id"] == ["c"]
    assert query["state"] == [state]
    assert query["token_content_type"] == ["jwt"]


def test_exchange_code_saves_and_returns_the_token() -> None:
    store = MemoryTokenStore()

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert parse_qs(request.content.decode())["code"] == ["CODE"]
        return httpx2.Response(200, json=TOKEN)

    token = _exchange(store, handler)

    assert token["access_token"] == "A"
    assert store.token == {"access_token": "A", "refresh_token": "R"}


def test_refused_code_raises_authorization_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(400, json={"error": "invalid_grant"})

    with pytest.raises(AuthorizationError, match="invalid_grant"):
        _exchange(MemoryTokenStore(), handler)


def test_token_that_cannot_be_saved_raises() -> None:
    class BrokenStore(MemoryTokenStore):
        def save(self, token) -> None:
            raise OSError("read-only")

    with pytest.raises(TokenStoreError, match="read-only"):
        _exchange(BrokenStore(), lambda r: httpx2.Response(200, json=TOKEN))


def test_env_file_store_round_trip_keeps_other_entries(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("LIBANAF_AUTH__CLIENT_ID=test\n")
    store = EnvFileTokenStore(env_file)

    store.save({"access_token": "A2", "refresh_token": "R2", "expires_in": 3600})

    assert store.load() == {"access_token": "A2", "refresh_token": "R2"}
    assert "LIBANAF_AUTH__CLIENT_ID=test" in env_file.read_text()


def test_env_file_store_without_tokens_loads_empty(tmp_path: Path) -> None:
    assert EnvFileTokenStore(tmp_path / "missing.env").load() == {}
