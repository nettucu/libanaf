from unittest.mock import patch

from typer.testing import CliRunner

from libanaf.cli import app
from libanaf.config import AuthSettings, Settings
from libanaf.exceptions import AuthorizationError

runner = CliRunner()
SETTINGS = Settings(auth=AuthSettings(client_id="test_client", client_secret="test_secret", redirect_uri="https://r"))


def _invoke_auth(authorize_results: list[Exception | None], confirm: bool) -> tuple[int, int]:
    """Run ``libanaf auth`` with each authorization attempt raising or returning the next result."""
    with (
        patch("libanaf.cli.app.get_settings", return_value=SETTINGS),
        patch("libanaf.cli.app.setup_logging"),
        patch("libanaf.cli.auth.ensure_tls_cert", return_value=("c", "k")),
        patch("libanaf.cli.auth._authorize", side_effect=authorize_results) as authorize,
        patch("typer.confirm", return_value=confirm),
    ):
        exit_code = runner.invoke(app, ["auth"]).exit_code
    return exit_code, authorize.call_count


def test_auth_exits_on_denied_and_no_retry():
    exit_code, attempts = _invoke_auth([AuthorizationError("access_denied")], confirm=False)
    assert (exit_code, attempts) == (1, 1)


def test_auth_retries_on_denied():
    exit_code, attempts = _invoke_auth([AuthorizationError("access_denied"), None], confirm=True)
    assert (exit_code, attempts) == (0, 2)
