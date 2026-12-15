"""ANAF OAuth2 authorization-code flow, without a browser or a callback server."""

import logging
from typing import Any

import httpx2
from authlib.common.errors import AuthlibBaseError
from authlib.integrations.httpx_client import AsyncOAuth2Client

from libanaf.auth.tokens import TokenStore, save_issued_token
from libanaf.config import AuthSettings
from libanaf.exceptions import AuthorizationError

logger = logging.getLogger(__name__)


class OAuthFlow:
    """Builds the authorization URL and exchanges the code ANAF redirects back with for a token.

    The consumer opens the URL, receives the redirect and checks its ``state`` against the one returned by
    ``authorization_url()``.
    """

    def __init__(
        self, auth: AuthSettings, store: TokenStore, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        """Args:
        auth: OAuth client credentials and ANAF endpoints.
        store: Where ``exchange_code`` saves the token.
        transport: httpx2 transport, for tests.
        """
        self.auth = auth
        self.store = store
        self.transport = transport

    def _client(self) -> AsyncOAuth2Client:
        return AsyncOAuth2Client(
            client_id=self.auth.client_id,
            client_secret=self.auth.client_secret,
            redirect_uri=self.auth.redirect_uri,
            scope="",
            transport=self.transport,
        )

    def authorization_url(self) -> tuple[str, str]:
        """Return the ANAF consent URL and the ``state`` the redirect must echo back.

        Returns:
            tuple: ``(url, state)``.
        """
        url, state = self._client().create_authorization_url(self.auth.auth_url, token_content_type="jwt")
        return url, state

    async def exchange_code(self, code: str, state: str) -> dict[str, Any]:
        """Exchange the authorization code for a token, save it and return it.

        Args:
            code: The ``code`` from ANAF's redirect.
            state: The ``state`` from ANAF's redirect, already checked by the caller.

        Returns:
            dict: The token from the token endpoint.

        Raises:
            AuthorizationError: If ANAF refuses the code.
            TokenStoreError: If the token cannot be saved.
        """
        async with self._client() as client:
            try:
                token = await client.fetch_token(self.auth.token_url, code=code, state=state, token_content_type="jwt")
            except AuthlibBaseError as e:
                raise AuthorizationError(f"ANAF refused the authorization code: {e}") from e
        save_issued_token(self.store, token)
        logger.info("ANAF issued and saved a new token")
        return dict(token)
