from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import aiofiles

from libanaf.auth.tokens import TokenStore
from libanaf.config import AuthSettings, EfacturaSettings, RetrySettings
from libanaf.exceptions import AnafRequestError
from libanaf.invoices.client import EFacturaClient
from libanaf.invoices.store import DownloadStore

ProgressCallback = Callable[[int, int], None]
"""Called as ``on_progress(done, total)`` after each XML→PDF conversion attempt."""

logger: logging.Logger = logging.getLogger(__name__)


@dataclass
class ProcessOutcome:
    """What one ``process_invoices()`` run did with the downloaded files.

    Attributes:
        converted: PDFs written by this run.
        already_converted: XMLs that already had their PDF.
        failed: ZIP or XML path to failure reason, for files this run could not unzip or convert.
    """

    converted: list[Path] = field(default_factory=list)
    already_converted: int = 0
    failed: dict[Path, str] = field(default_factory=dict)


async def _convert(
    client: EFacturaClient, store: DownloadStore, xml: Path, pdf: Path, semaphore: asyncio.Semaphore
) -> None:
    """Convert one XML invoice to PDF through ANAF's ``xml2pdf``, throttled by ``semaphore``.

    Raises:
        AnafRequestError: If ANAF refuses or fails the conversion.
        OSError: If the XML cannot be read or the PDF cannot be written.
        UnicodeDecodeError: If the XML is not valid UTF-8.
        TokenExpiredError: If the OAuth2 token cannot be refreshed.
        TokenStoreError: If a refreshed token cannot be saved.
    """
    async with semaphore:
        await asyncio.sleep(0.5)
        async with aiofiles.open(xml) as f:
            data = await f.read()
        content = await client.xml2pdf(data)
    store.save_anaf_pdf(pdf, content)


async def _convert_all(
    client: EFacturaClient,
    store: DownloadStore,
    files_to_process: dict[Path, Path],
    outcome: ProcessOutcome,
    on_progress: ProgressCallback | None,
) -> None:
    """Convert every XML in ``files_to_process``; a file that fails is recorded in ``outcome.failed``.

    Raises:
        TokenExpiredError: If the OAuth2 token cannot be refreshed; ends the run.
        TokenStoreError: If a refreshed token cannot be saved; ends the run.
    """
    semaphore = asyncio.Semaphore(2)
    total = len(files_to_process)
    done = 0

    async def one(xml: Path, pdf: Path) -> None:
        nonlocal done
        try:
            await _convert(client, store, xml, pdf, semaphore)
            outcome.converted.append(pdf)
        except (AnafRequestError, OSError, UnicodeDecodeError) as e:
            logger.error(f"Error converting {xml}: {e}")
            outcome.failed[xml] = str(e)
        done += 1
        if on_progress:
            on_progress(done, total)

    async with asyncio.TaskGroup() as group:
        for xml, pdf in files_to_process.items():
            group.create_task(one(xml, pdf))


def process_invoices(
    token_store: TokenStore,
    *,
    download_dir: Path,
    auth: AuthSettings,
    efactura: EfacturaSettings,
    retry: RetrySettings,
    on_progress: ProgressCallback | None = None,
) -> ProcessOutcome:
    """Unzip the downloaded invoices and convert every XML without a PDF through ANAF's ``xml2pdf``.

    Args:
        token_store: Holds the OAuth token; a refreshed token is saved there.
        download_dir: Directory holding the downloaded ZIPs; XML and PDF files are written there.
        auth: OAuth client settings, for the token refresh.
        efactura: e-Factura endpoint URLs.
        retry: Retry policy for the ANAF calls.
        on_progress: Optional ``(done, total)`` callback after each conversion attempt.

    Returns:
        ProcessOutcome: PDFs written, XMLs already converted, and the per-file failures.

    Raises:
        TokenExpiredError: If the OAuth2 token cannot be refreshed.
        TokenStoreError: If a refreshed token cannot be saved.
    """
    store = DownloadStore(download_dir)
    outcome = ProcessOutcome(failed=store.extract())

    pending = store.xmls_without_anaf_pdf()
    outcome.already_converted = len(store.xmls()) - len(pending)
    files_to_process = {xml: store.new_anaf_pdf_path(xml) for xml in pending}

    if files_to_process:

        async def run() -> None:
            async with EFacturaClient(auth, efactura, retry, token_store) as client:
                await _convert_all(client, store, files_to_process, outcome, on_progress)

        try:
            asyncio.run(run())
        except ExceptionGroup as group:
            # TaskGroup wraps the error that ended the run (token refresh or save); raise it as is.
            raise group.exceptions[0] from None
    return outcome
