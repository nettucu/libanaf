"""Tests for ``download()``: the SyncOutcome of a run and whole-run failures.

``fetch_invoice_list`` and ``AnafAuthClient`` are patched over an ``httpx.MockTransport``
(temporary until one e-Factura client per run, #4).
"""

import importlib
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from authlib.oauth2.rfc6749.errors import OAuth2Error

from libanaf.config import AuthSettings, RetrySettings, Settings, StorageSettings
from libanaf.exceptions import AnafRequestError, TokenExpiredError
from libanaf.invoices.download import SyncOutcome, download

# The package re-exports the function under the module's name, so fetch the module itself.
download_module = importlib.import_module("libanaf.invoices.download")

ZIP = b"PK\x03\x04 zip bytes"


def _handler(request: httpx.Request) -> httpx.Response:
    message_id = request.url.params["id"]
    if message_id.startswith("ok"):
        return httpx.Response(200, content=ZIP, headers={"content-type": "application/zip"})
    if message_id == "refused":
        return httpx.Response(200, json={"eroare": "Nu aveti dreptul"}, headers={"content-type": "application/json"})
    return httpx.Response(500, text="boom")


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Patch settings, the message list and the OAuth client; return a setter for the listed Messages."""
    settings = Settings(
        auth=AuthSettings(client_id="c", client_secret="s", redirect_uri="https://r.example"),
        storage=StorageSettings(download_dir=tmp_path, default_cif=1),
        retry=RetrySettings(count=1, delay=0, backoff_factor=0, max_delay=0),
    )
    monkeypatch.setattr(download_module, "get_settings", lambda: settings)

    auth_client = MagicMock()
    auth_client.get_client.side_effect = lambda: httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    monkeypatch.setattr(download_module, "AnafAuthClient", lambda **_: auth_client)

    listed: list[dict[str, str]] = []

    async def fake_fetch(days, cif, filter):
        return {"mesaje": listed}

    monkeypatch.setattr(download_module, "fetch_invoice_list", fake_fetch)
    return tmp_path, listed


def _message(message_id: str) -> dict[str, str]:
    return {"id": message_id, "id_solicitare": f"req-{message_id}"}


def test_outcome_counts_downloaded_present_and_failed(setup) -> None:
    download_dir, listed = setup
    (download_dir / "present.zip").write_bytes(ZIP)
    listed += [_message("ok"), _message("present"), _message("refused"), _message("broken")]
    progress: list[tuple[int, int]] = []

    outcome = download(on_progress=lambda done, total: progress.append((done, total)))

    assert outcome.listed == 4
    assert outcome.already_present == 1
    assert outcome.downloaded == [download_dir / "ok.zip"]
    assert (download_dir / "ok.zip").read_bytes() == ZIP
    assert set(outcome.failed) == {"refused", "broken"}
    assert "Nu aveti dreptul" in outcome.failed["refused"]
    assert "500" in outcome.failed["broken"]
    assert progress[-1] == (3, 3)


def test_nothing_listed_is_an_empty_outcome(setup) -> None:
    assert download() == SyncOutcome(listed=0, already_present=0)


def test_listing_failure_raises(setup, monkeypatch: pytest.MonkeyPatch) -> None:
    async def failing_fetch(days, cif, filter):
        raise AnafRequestError("HTTP Error 503")

    monkeypatch.setattr(download_module, "fetch_invoice_list", failing_fetch)

    with pytest.raises(AnafRequestError, match="503"):
        download()


def test_token_refresh_failure_during_downloads_raises(setup, monkeypatch: pytest.MonkeyPatch) -> None:
    _, listed = setup
    listed.append(_message("ok"))

    def refused(request: httpx.Request) -> httpx.Response:
        raise OAuth2Error("invalid_grant")

    auth_client = MagicMock()
    auth_client.get_client.side_effect = lambda: httpx.AsyncClient(transport=httpx.MockTransport(refused))
    monkeypatch.setattr(download_module, "AnafAuthClient", lambda **_: auth_client)

    with pytest.raises(TokenExpiredError):
        download()


def test_import_libanaf_works_without_cli_extra() -> None:
    blocker = (
        "import sys\n"
        "class Block:\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name.split('.')[0] in ('rich', 'typer'):\n"
        "            raise ImportError(name)\n"
        "sys.meta_path.insert(0, Block())\n"
        "import libanaf, libanaf.sync_report\n"
    )
    subprocess.run([sys.executable, "-c", blocker], check=True)


def test_write_failure_fails_only_that_message_and_leaves_no_zip(setup) -> None:
    download_dir, listed = setup
    listed += [_message("ok"), _message("ok-unwritable")]
    (download_dir / "ok-unwritable.zip.part").mkdir()  # writing there raises IsADirectoryError, an OSError

    outcome = download()

    assert outcome.downloaded == [download_dir / "ok.zip"]
    assert set(outcome.failed) == {"ok-unwritable"}
    assert not (download_dir / "ok-unwritable.zip").exists()
