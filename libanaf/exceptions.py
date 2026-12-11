class AnafException(Exception):
    """Base exception for libanaf."""

    pass


class AnafRequestError(AnafException):
    """Raised when an API request fails."""

    pass


class AuthorizationError(AnafException):
    """Raised when OAuth2 authorization is denied or fails."""

    pass


class TokenExpiredError(AuthorizationError):
    """Raised when both the access token and refresh token are expired.

    This signals that a hard re-authorization (``libanaf auth``) is required
    because the refresh token can no longer be used to obtain a new access token.
    """

    pass


class SpvSessionError(AuthorizationError):
    """Raised when the SPV session is missing or ANAF bounced the request to the certificate login.

    A new session must be bootstrapped with the qualified certificate (e.g. in a browser
    with vToken) and its cookies imported again via ``libanaf spv import-cookies``.
    """

    pass


class ConfigurationError(AnafException, ValueError):
    """Raised when a run cannot start because a setting is missing or invalid (e.g. no CIF).

    Subclasses ``ValueError`` so callers that caught the former ``ValueError`` keep working.
    """

    pass


class AnafMessageError(AnafRequestError):
    """Raised when ANAF answers a Message download with an ``{"eroare": ...}`` payload instead of the ZIP.

    Attributes:
        message_id: The Message ANAF refused.
        eroare: ANAF's error text.
    """

    def __init__(self, message_id: str, eroare: str) -> None:
        super().__init__(f"ANAF refused Message {message_id}: {eroare}")
        self.message_id = message_id
        self.eroare = eroare


class TokenStoreError(AnafException):
    """Raised when a token ANAF issued cannot be saved.

    ANAF rotates the refresh token on every issue, so the run stops: carrying on with an unsaved token would
    force a browser re-authentication next time.
    """
