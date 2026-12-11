"""Exit codes of ``libanaf invoices download`` (systemd reads them)."""

from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from libanaf.cli import app
from libanaf.config import AuthSettings, Settings, StateSettings
from libanaf.exceptions import AnafRequestError, ConfigurationError, TokenExpiredError
from libanaf.invoices.download import SyncOutcome

runner = CliRunner()


def _invoke(result: SyncOutcome | Exception, tmp_path: Path) -> int:
    settings = Settings(
        auth=AuthSettings(client_id="c", client_secret="s", redirect_uri="https://r.example"),
        state=StateSettings(state_file=tmp_path / "state.json"),
    )

    def fake_download(*args: object, **kwargs: object) -> SyncOutcome:
        if isinstance(result, Exception):
            raise result
        return result

    with (
        patch("libanaf.cli.app.get_settings", return_value=settings),
        patch("libanaf.cli.app.setup_logging"),
        patch("libanaf.cli.invoices.download.download", fake_download),
    ):
        return runner.invoke(app, ["invoices", "download"]).exit_code


@pytest.mark.parametrize(
    ("result", "exit_code"),
    [
        (SyncOutcome(listed=1, already_present=0, downloaded=[Path("a.zip")]), 0),
        (SyncOutcome(listed=2, already_present=0, failed={"42": "HTTP 500"}), 0),
        (AnafRequestError("HTTP Error 503"), 1),
        (TokenExpiredError("dead"), 1),
        (ConfigurationError("No CIF"), 2),
    ],
    ids=["success", "partial", "anaf-down", "token-expired", "configuration"],
)
def test_exit_code(result: SyncOutcome | Exception, exit_code: int, tmp_path: Path) -> None:
    assert _invoke(result, tmp_path) == exit_code
