"""Tests for ``download()``: the SyncOutcome of a run and whole-run failures.

ANAF is an ``httpx.MockTransport`` behind the real ``EFacturaClient``; ``get_settings`` is patched until #8.
"""

import functools
import importlib
import subprocess
import sys
import time
from pathlib import Path

import httpx
import jwt
import pytest

from libanaf.auth import MemoryTokenStore
from libanaf.config import AuthSettings, RetrySettings, Settings, StorageSettings
from libanaf.exceptions import AnafRequestError, ConfigurationError, TokenExpiredError
from libanaf.invoices.client import EFacturaClient
from libanaf.invoices.download import SyncOutcome, download

# The package re-exports the function under the module's name, so fetch the module itself.
download_module = importlib.import_module("libanaf.invoices.download")

ZIP = b"PK\x03\x04 zip bytes"


class FakeAnaf:
    """Answers the list and download endpoints and refuses every refresh; ``listed`` holds the Messages to list."""

    def __init__(self) -> None:
        self.listed: list[dict[str, str]] = []
        self.list_status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/token"):
            return httpx.Response(400, json={"error": "invalid_grant"})
        if request.url.path.endswith("listaMesajeFactura"):
            return httpx.Response(self.list_status, json={"mesaje": self.listed})
        message_id = request.url.params["id"]
        if message_id.startswith("ok"):
            return httpx.Response(200, content=ZIP, headers={"content-type": "application/zip"})
        if message_id == "refused":
            return httpx.Response(
                200, json={"eroare": "Nu aveti dreptul"}, headers={"content-type": "application/json"}
            )
        return httpx.Response(500, text="boom")


def _token(expires_in: int) -> MemoryTokenStore:
    access = jwt.encode({"exp": int(time.time()) + expires_in, "token_type": "Bearer"}, "k")
    return MemoryTokenStore({"access_token": access, "refresh_token": "R1"})


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Patch settings and route the e-Factura client to a fake ANAF; return the download dir and the fake."""
    settings = Settings(
        auth=AuthSettings(client_id="c", client_secret="s", redirect_uri="https://r.example"),
        storage=StorageSettings(download_dir=tmp_path, default_cif=1),
        retry=RetrySettings(count=1, delay=0, backoff_factor=0, max_delay=0),
    )
    monkeypatch.setattr(download_module, "get_settings", lambda: settings)
    anaf = FakeAnaf()
    client = functools.partial(EFacturaClient, transport=httpx.MockTransport(anaf))
    monkeypatch.setattr(download_module, "EFacturaClient", client)
    return tmp_path, anaf


def _message(message_id: str) -> dict[str, str]:
    return {
        "id": message_id,
        "id_solicitare": f"req-{message_id}",
        "cif": "1",
        "data_creare": "202612110900",
        "tip": "FACTURA PRIMITA",
        "detalii": "",
    }


def test_outcome_counts_downloaded_present_and_failed(setup) -> None:
    download_dir, anaf = setup
    (download_dir / "present.zip").write_bytes(ZIP)
    anaf.listed += [_message("ok"), _message("present"), _message("refused"), _message("broken")]
    progress: list[tuple[int, int]] = []

    outcome = download(on_progress=lambda done, total: progress.append((done, total)), token_store=_token(3600))

    assert outcome.listed == 4
    assert outcome.already_present == 1
    assert outcome.downloaded == [download_dir / "ok.zip"]
    assert (download_dir / "ok.zip").read_bytes() == ZIP
    assert set(outcome.failed) == {"refused", "broken"}
    assert "Nu aveti dreptul" in outcome.failed["refused"]
    assert "500" in outcome.failed["broken"]
    assert progress[-1] == (3, 3)


def test_nothing_listed_is_an_empty_outcome(setup) -> None:
    assert download(token_store=_token(3600)) == SyncOutcome(listed=0, already_present=0)


def test_listing_failure_raises(setup) -> None:
    _, anaf = setup
    anaf.list_status = 503

    with pytest.raises(AnafRequestError, match="503"):
        download(token_store=_token(3600))


def test_no_cif_is_a_configuration_error(setup, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        download_module,
        "get_settings",
        lambda: Settings(auth=AuthSettings(client_id="c", client_secret="s", redirect_uri="r")),
    )

    with pytest.raises(ConfigurationError, match="LIBANAF_STORAGE__DEFAULT_CIF"):
        download(token_store=_token(3600))


def test_dead_refresh_token_raises_token_expired(setup) -> None:
    _, anaf = setup
    anaf.listed.append(_message("ok"))

    with pytest.raises(TokenExpiredError):
        download(token_store=_token(-10))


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
    download_dir, anaf = setup
    anaf.listed += [_message("ok"), _message("ok-unwritable")]
    (download_dir / "ok-unwritable.zip.part").mkdir()  # writing there raises IsADirectoryError, an OSError

    outcome = download(token_store=_token(3600))

    assert outcome.downloaded == [download_dir / "ok.zip"]
    assert set(outcome.failed) == {"ok-unwritable"}
    assert not (download_dir / "ok-unwritable.zip").exists()
