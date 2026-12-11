"""Where OAuth tokens are kept between runs: the ``TokenStore`` port and its adapters."""

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

from dotenv import dotenv_values, set_key

from libanaf.exceptions import TokenStoreError

logger = logging.getLogger(__name__)

ACCESS_TOKEN_KEY = "LIBANAF_CONNECTION__ACCESS_TOKEN"
REFRESH_TOKEN_KEY = "LIBANAF_CONNECTION__REFRESH_TOKEN"


class TokenStore(Protocol):
    """Loads and saves the ``access_token`` / ``refresh_token`` pair."""

    def load(self) -> dict[str, str]:
        """Return the stored tokens; a token never saved is absent from the dict."""
        ...

    def save(self, token: Mapping[str, Any]) -> None:
        """Save ``token["access_token"]`` and ``token["refresh_token"]``; raise if they cannot be saved."""
        ...


class EnvFileTokenStore:
    """Tokens kept in an env file under the ``LIBANAF_CONNECTION__*`` keys (the CLI and cabinet share it)."""

    def __init__(self, path: Path) -> None:
        """Args:
        path: The env file; ``save`` creates it if missing.
        """
        self.path = path

    def load(self) -> dict[str, str]:
        """Return the tokens found in the env file.

        Returns:
            dict: ``access_token`` and ``refresh_token`` when set.
        """
        values = dotenv_values(self.path)
        stored = {"access_token": values.get(ACCESS_TOKEN_KEY), "refresh_token": values.get(REFRESH_TOKEN_KEY)}
        return {key: value for key, value in stored.items() if value}

    def save(self, token: Mapping[str, Any]) -> None:
        """Write both tokens to the env file in place, keeping its other entries.

        Args:
            token: Mapping with ``access_token`` and ``refresh_token``, as Authlib returns it.

        Raises:
            OSError: If the env file cannot be written.
        """
        set_key(self.path, ACCESS_TOKEN_KEY, token["access_token"])
        set_key(self.path, REFRESH_TOKEN_KEY, token["refresh_token"])


class MemoryTokenStore:
    """Tokens kept in memory, for tests."""

    def __init__(self, token: Mapping[str, str] | None = None) -> None:
        """Args:
        token: Initial tokens.
        """
        self.token: dict[str, str] = dict(token or {})

    def load(self) -> dict[str, str]:
        """Return a copy of the stored tokens."""
        return dict(self.token)

    def save(self, token: Mapping[str, Any]) -> None:
        """Keep both tokens."""
        self.token = {"access_token": token["access_token"], "refresh_token": token["refresh_token"]}


def save_issued_token(store: TokenStore, token: Mapping[str, Any]) -> None:
    """Save a token ANAF just issued, before anything uses it.

    Args:
        store: Where the token goes.
        token: The token from the token endpoint.

    Raises:
        TokenStoreError: If the store fails, whatever the store raised.
    """
    try:
        store.save(token)
    except Exception as e:
        logger.error(f"Could not save the token ANAF issued: {e}")
        raise TokenStoreError(f"Could not save the token ANAF issued: {e}") from e
