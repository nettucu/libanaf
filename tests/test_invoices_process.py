"""Tests for ``process_invoices()``: the ProcessOutcome of a run and whole-run failures.

ANAF is an ``httpx2.MockTransport`` behind the real ``EFacturaClient``.
"""

import functools
import importlib
import time
import zipfile
from pathlib import Path

import httpx2
import jwt
import pytest

from libanaf.auth import MemoryTokenStore
from libanaf.config import AuthSettings, EfacturaSettings, RetrySettings
from libanaf.exceptions import TokenExpiredError
from libanaf.invoices.client import EFacturaClient
from libanaf.invoices.process import ProcessOutcome, process_invoices
from libanaf.invoices.store import DownloadStore

# The package re-exports the function under the module's name, so fetch the module itself.
process_module = importlib.import_module("libanaf.invoices.process")

FIXTURE_XML = (Path(__file__).parent / "fixtures" / "invoice-simple.xml").read_bytes()
PDF = b"%PDF-1.4 converted"


def _token(expires_in: int) -> MemoryTokenStore:
    access = jwt.encode({"exp": int(time.time()) + expires_in, "token_type": "Bearer"}, "k")
    return MemoryTokenStore({"access_token": access, "refresh_token": "R1"})


def _zip(path: Path, xml: bytes) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"{path.stem}.xml", xml)
        archive.writestr(f"semnatura_{path.stem}.xml", b"<sig/>")


def _process(download_dir: Path, token_store: MemoryTokenStore, **kwargs) -> ProcessOutcome:
    return process_invoices(
        token_store,
        download_dir=download_dir,
        auth=AuthSettings(client_id="c", client_secret="s", redirect_uri="https://r.example"),
        efactura=EfacturaSettings(),
        retry=RetrySettings(count=1, delay=0, backoff_factor=0, max_delay=0),
        **kwargs,
    )


@pytest.fixture
def anaf(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Route the e-Factura client to a fake ANAF that refuses XMLs containing ``REFUSE``; return the XMLs it got."""
    received: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/token"):
            return httpx2.Response(400, json={"error": "invalid_grant"})
        body = request.content.decode()
        received.append(body)
        if "REFUSE" in body:
            return httpx2.Response(200, json={"eroare": "XML invalid"}, headers={"content-type": "application/json"})
        return httpx2.Response(200, content=PDF, headers={"content-type": "application/pdf"})

    monkeypatch.setattr(
        process_module, "EFacturaClient", functools.partial(EFacturaClient, transport=httpx2.MockTransport(handler))
    )
    return received


def test_outcome_counts_converted_already_converted_and_failed(tmp_path: Path, anaf: list[str]) -> None:
    _zip(tmp_path / "1.zip", FIXTURE_XML)
    _zip(tmp_path / "2.zip", b"<Invoice>REFUSE</Invoice>")
    (tmp_path / "bad.zip").write_bytes(b"not a zip")
    done = tmp_path / "3_3.xml"
    done.write_bytes(FIXTURE_XML)
    DownloadStore(tmp_path).new_anaf_pdf_path(done).write_bytes(PDF)
    progress: list[tuple[int, int]] = []

    outcome = _process(tmp_path, _token(3600), on_progress=lambda d, t: progress.append((d, t)))

    converted = DownloadStore(tmp_path).new_anaf_pdf_path(tmp_path / "1_1.xml")
    assert outcome.converted == [converted]
    assert converted.read_bytes() == PDF
    assert outcome.already_converted == 1
    assert set(outcome.failed) == {tmp_path / "bad.zip", tmp_path / "2_2.xml"}
    assert "XML invalid" in outcome.failed[tmp_path / "2_2.xml"]
    assert not list(tmp_path.glob("*.part"))
    assert progress[-1] == (2, 2)


def test_nothing_to_convert_makes_no_anaf_call(tmp_path: Path, anaf: list[str]) -> None:
    assert _process(tmp_path, _token(3600)) == ProcessOutcome()
    assert anaf == []


def test_dead_refresh_token_raises_token_expired(tmp_path: Path, anaf: list[str]) -> None:
    _zip(tmp_path / "1.zip", FIXTURE_XML)

    with pytest.raises(TokenExpiredError):
        _process(tmp_path, _token(-10))
    assert not list(tmp_path.glob("*.pdf"))
