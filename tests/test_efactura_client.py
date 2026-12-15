"""``EFacturaClient`` over ``httpx2.MockTransport``: calls, token refresh and error translation."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx2
import jwt
import pytest

from libanaf.auth import MemoryTokenStore
from libanaf.config import AuthSettings, EfacturaSettings, RetrySettings
from libanaf.exceptions import AnafMessageError, AnafRequestError, TokenExpiredError, TokenStoreError
from libanaf.invoices.client import EFacturaClient, EFacturaMessage

AUTH = AuthSettings(
    client_id="c", client_secret="s", redirect_uri="https://r.example", token_url="https://anaf.test/token"
)
EFACTURA = EfacturaSettings(
    message_list_url="https://anaf.test/list",
    download_url="https://anaf.test/download",
    xml2pdf_url="https://anaf.test/xml2pdf",
)
RETRY = RetrySettings(count=3, delay=0, backoff_factor=0, max_delay=0)
MESSAGE = {
    "id": "3001",
    "id_solicitare": "5001",
    "cif": "123",
    "data_creare": "202612110900",
    "tip": "FACTURA PRIMITA",
    "detalii": "Factura cu id_incarcare=5001 emisa de cif_emitent=456 pentru cif_beneficiar=123",
}


def _jwt(expires_in: int) -> str:
    return jwt.encode({"exp": int(time.time()) + expires_in, "token_type": "Bearer"}, "k")


def _run(
    handler: Callable[[httpx2.Request], httpx2.Response],
    call: Callable[[EFacturaClient], Awaitable[Any]],
    store: MemoryTokenStore | None = None,
) -> Any:
    store = store or MemoryTokenStore({"access_token": _jwt(3600), "refresh_token": "R1"})

    async def go():
        async with EFacturaClient(AUTH, EFACTURA, RETRY, store, transport=httpx2.MockTransport(handler)) as client:
            return await call(client)

    return asyncio.run(go())


def test_list_messages_returns_typed_messages() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"mesaje": [MESSAGE]})

    messages = _run(handler, lambda c: c.list_messages(7, 123))

    assert messages == [EFacturaMessage(**MESSAGE)]
    assert dict(seen[0].url.params) == {"zile": "7", "cif": "123", "filtru": "P"}


def test_list_messages_eroare_payload_raises() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"eroare": "CIF invalid"})

    with pytest.raises(AnafRequestError, match="CIF invalid"):
        _run(handler, lambda c: c.list_messages(7, 1))


def test_download_zip_returns_bytes() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.url.params["id"] == "3001"
        return httpx2.Response(200, content=b"PK zip", headers={"content-type": "application/zip"})

    assert _run(handler, lambda c: c.download_zip("3001")) == b"PK zip"


def test_download_zip_eroare_payload_is_a_message_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"eroare": "Nu aveti dreptul"}, headers={"content-type": "application/json"})

    with pytest.raises(AnafMessageError) as excinfo:
        _run(handler, lambda c: c.download_zip("3001"))

    assert (excinfo.value.message_id, excinfo.value.eroare) == ("3001", "Nu aveti dreptul")


def test_xml2pdf_posts_the_xml_and_returns_the_pdf() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.content == b"<Invoice/>"
        return httpx2.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})

    assert _run(handler, lambda c: c.xml2pdf("<Invoice/>")) == b"%PDF"


def test_expired_access_token_is_refreshed_and_saved_before_the_request() -> None:
    """ANAF rotates the refresh token: the new pair is in the store before the API call goes out (#7)."""
    fresh = _jwt(3600)
    store = MemoryTokenStore({"access_token": _jwt(-10), "refresh_token": "R1"})

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/token":
            return httpx2.Response(
                200, json={"access_token": fresh, "refresh_token": "R2", "token_type": "Bearer", "expires_in": 3600}
            )
        assert store.token == {"access_token": fresh, "refresh_token": "R2"}
        assert request.headers["authorization"] == f"Bearer {fresh}"
        return httpx2.Response(200, json={"mesaje": []})

    assert _run(handler, lambda c: c.list_messages(1, 1), store) == []


def test_refused_refresh_token_raises_token_expired() -> None:
    store = MemoryTokenStore({"access_token": _jwt(-10), "refresh_token": "dead"})

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(400, json={"error": "invalid_grant"})

    with pytest.raises(TokenExpiredError):
        _run(handler, lambda c: c.list_messages(1, 1), store)


def test_no_stored_token_raises_token_expired() -> None:
    with pytest.raises(TokenExpiredError):
        _run(lambda r: httpx2.Response(200), lambda c: c.list_messages(1, 1), MemoryTokenStore())


def test_refreshed_token_that_cannot_be_saved_stops_the_call() -> None:
    class BrokenStore(MemoryTokenStore):
        def save(self, token) -> None:
            raise OSError("disk full")

    store = BrokenStore({"access_token": _jwt(-10), "refresh_token": "R1"})
    calls: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(request.url.path)
        return httpx2.Response(200, json={"access_token": _jwt(3600), "refresh_token": "R2", "token_type": "Bearer"})

    with pytest.raises(TokenStoreError, match="disk full"):
        _run(handler, lambda c: c.list_messages(1, 1), store)
    assert calls == ["/token"]


def test_5xx_is_retried() -> None:
    answers = iter([httpx2.Response(503), httpx2.Response(200, json={"mesaje": []})])

    assert _run(lambda r: next(answers), lambda c: c.list_messages(1, 1)) == []


def test_4xx_is_not_retried() -> None:
    calls: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        return httpx2.Response(404, text="not found")

    with pytest.raises(AnafRequestError, match="404"):
        _run(handler, lambda c: c.list_messages(1, 1))
    assert len(calls) == 1


def test_transport_error_after_retries_raises_anaf_request_error() -> None:
    calls: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        raise httpx2.ConnectError("down")

    with pytest.raises(AnafRequestError, match="down"):
        _run(handler, lambda c: c.list_messages(1, 1))
    assert len(calls) == RETRY.count
