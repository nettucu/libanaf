"""The e-Factura API client: list Messages, download a ZIP, convert XML to PDF, refresh the token."""

import json
import logging
from types import TracebackType
from typing import Any, Self

import httpx2
import jwt
from authlib.common.errors import AuthlibBaseError
from authlib.integrations.httpx_client import AsyncOAuth2Client
from pydantic import BaseModel

from libanaf.auth.tokens import TokenStore, save_issued_token
from libanaf.config import AuthSettings, EfacturaSettings, RetrySettings
from libanaf.exceptions import AnafMessageError, AnafRequestError, TokenExpiredError
from libanaf.invoices._retry import anaf_retrying
from libanaf.types import Filter

logger = logging.getLogger(__name__)


class EFacturaMessage(BaseModel):
    """One entry of ANAF's Message list (``listaMesajeFactura``)."""

    id: str
    id_solicitare: str
    cif: str
    data_creare: str  # YYYYMMDDHHMM
    tip: str
    detalii: str


def _is_error_payload(response: httpx2.Response) -> bool:
    """ANAF answers some failures with HTTP 200 and a JSON or text body instead of the file."""
    content_type = response.headers.get("content-type", "")
    return any(kind in content_type for kind in ("application/json", "text/plain"))


def _eroare(response: httpx2.Response) -> str:
    """Return ANAF's error text from an error payload."""
    try:
        return str(response.json().get("eroare", response.text))
    except ValueError:
        return response.text


class EFacturaClient:
    """Calls the e-Factura API with the stored token, refreshing and saving it when it expires.

    Use one per run: ``async with EFacturaClient(...) as client:``.
    """

    def __init__(
        self,
        auth: AuthSettings,
        efactura: EfacturaSettings,
        retry: RetrySettings,
        store: TokenStore,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        """Args:
        auth: OAuth client credentials and the token endpoint.
        efactura: e-Factura endpoint URLs.
        retry: Retry policy for transient failures.
        store: Holds the token; a refreshed token is saved here before the request continues.
        transport: httpx2 transport, for tests.
        """
        self.efactura = efactura
        self.retry = retry
        self.store = store
        self._oauth = AsyncOAuth2Client(
            client_id=auth.client_id,
            client_secret=auth.client_secret,
            scope="",
            token_endpoint=auth.token_url,
            update_token=self._save_refreshed,
            transport=transport,
        )
        stored = store.load()
        if access_token := stored.get("access_token"):
            claims = jwt.decode(access_token, options={"verify_signature": False})
            self._oauth.token = {
                "access_token": access_token,
                "token_type": claims.get("token_type", "Bearer"),
                "expires_at": claims["exp"],
                "refresh_token": stored.get("refresh_token"),
            }

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        await self._oauth.aclose()

    async def _save_refreshed(self, token: dict[str, Any], **_: Any) -> None:
        """Authlib awaits this after a refresh, before the request that triggered it goes out."""
        save_issued_token(self.store, token)
        logger.info("Refreshed the ANAF access token and saved it")

    async def _request(self, method: str, url: str, **kwargs: Any) -> httpx2.Response:
        """Send a request, retrying transient failures, and translate what still fails.

        Raises:
            TokenExpiredError: If there is no token or the refresh token is refused.
            TokenStoreError: If a refreshed token cannot be saved.
            AnafRequestError: On an HTTP error or a transport error after the retries.
        """
        logger.info(f"ANAF request: {method} {url} params={kwargs.get('params')}")
        try:
            async for attempt in anaf_retrying(self.retry, logger):
                with attempt:
                    response = await self._oauth.request(method, url, **kwargs)
                    logger.info(f"ANAF response: {response.status_code} {response.reason_phrase} for {url}")
                    response.raise_for_status()
                    return response
        except AuthlibBaseError as e:
            raise TokenExpiredError(f"ANAF OAuth2 token is expired and cannot be refreshed: {e}") from e
        except httpx2.HTTPStatusError as e:
            raise AnafRequestError(f"HTTP Error {e.response.status_code}: {e.response.text}") from e
        except httpx2.HTTPError as e:
            raise AnafRequestError(f"Request to ANAF failed: {e!r}") from e
        raise AssertionError("unreachable: anaf_retrying re-raises the last error")

    async def list_messages(self, days: int, cif: int, filter: Filter | None = Filter.P) -> list[EFacturaMessage]:
        """List the Messages of the last ``days`` days.

        Args:
            days: Days to look back (1-60).
            cif: Company CIF.
            filter: Message type (E, T, P, R); ``None`` lists all.

        Returns:
            list[EFacturaMessage]: The listed Messages.

        Raises:
            AnafRequestError: If the request fails, the body is not JSON or ANAF answers with ``eroare``.
            TokenExpiredError: If the token cannot be refreshed.
            TokenStoreError: If a refreshed token cannot be saved.
        """
        params = {"zile": str(days), "cif": str(cif)}
        if filter:
            params["filtru"] = filter.value
        response = await self._request("GET", self.efactura.message_list_url, params=params)
        try:
            data = response.json()
        except json.JSONDecodeError as e:
            raise AnafRequestError(f"Invalid JSON received from ANAF: {e}") from e
        if "eroare" in data:
            raise AnafRequestError(f"ANAF API Error: {data['eroare']}")
        messages = [EFacturaMessage.model_validate(message) for message in data.get("mesaje", [])]
        logger.info(f"ANAF listed {len(messages)} Message(s)")
        return messages

    async def download_zip(self, message_id: str) -> bytes:
        """Download a Message's ZIP.

        Args:
            message_id: The Message ID.

        Returns:
            bytes: The ZIP.

        Raises:
            AnafMessageError: If ANAF answers with an error payload instead of the ZIP.
            AnafRequestError: If the request fails.
            TokenExpiredError: If the token cannot be refreshed.
            TokenStoreError: If a refreshed token cannot be saved.
        """
        response = await self._request("GET", self.efactura.download_url, params={"id": message_id})
        if _is_error_payload(response):
            raise AnafMessageError(message_id, _eroare(response))
        return response.content

    async def xml2pdf(self, xml: str) -> bytes:
        """Convert an invoice's UBL XML to ANAF's PDF.

        Args:
            xml: The UBL XML.

        Returns:
            bytes: The PDF.

        Raises:
            AnafRequestError: If the request fails or ANAF answers with an error payload.
            TokenExpiredError: If the token cannot be refreshed.
            TokenStoreError: If a refreshed token cannot be saved.
        """
        response = await self._request(
            "POST", self.efactura.xml2pdf_url, headers={"Content-Type": "text/plain"}, content=xml, timeout=30.0
        )
        if _is_error_payload(response):
            raise AnafRequestError(f"ANAF could not convert the XML: {_eroare(response)}")
        return response.content
