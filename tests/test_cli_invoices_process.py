"""Exit codes of ``libanaf invoices process`` (systemd reads them)."""

from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from libanaf.cli import app
from libanaf.config import AuthSettings, Settings
from libanaf.exceptions import AnafRequestError, TokenExpiredError
from libanaf.invoices.process import ProcessOutcome

runner = CliRunner()


def _invoke(result: ProcessOutcome | Exception) -> int:
    settings = Settings(auth=AuthSettings(client_id="c", client_secret="s", redirect_uri="https://r.example"))

    def fake_process(*args: object, **kwargs: object) -> ProcessOutcome:
        if isinstance(result, Exception):
            raise result
        return result

    with (
        patch("libanaf.cli.app.get_settings", return_value=settings),
        patch("libanaf.cli.app.setup_logging"),
        patch("libanaf.cli.invoices.process.process_invoices", fake_process),
    ):
        return runner.invoke(app, ["invoices", "process"]).exit_code


@pytest.mark.parametrize(
    ("result", "exit_code"),
    [
        (ProcessOutcome(converted=[Path("a.pdf")], already_converted=2), 0),
        (ProcessOutcome(converted=[Path("a.pdf")], failed={Path("b.xml"): "HTTP 500"}), 1),
        (AnafRequestError("HTTP Error 503"), 1),
        (TokenExpiredError("dead"), 1),
    ],
    ids=["success", "partial", "anaf-down", "token-expired"],
)
def test_exit_code(result: ProcessOutcome | Exception, exit_code: int) -> None:
    assert _invoke(result) == exit_code
