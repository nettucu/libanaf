import asyncio
import contextlib
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from libanaf.auth.tokens import TokenStore
from libanaf.config import AuthSettings, EfacturaSettings, RetrySettings, StorageSettings
from libanaf.exceptions import AnafRequestError, ConfigurationError
from libanaf.invoices._utils import is_invoice_downloaded
from libanaf.invoices.client import EFacturaClient
from libanaf.types import Filter

ProgressCallback = Callable[[int, int], None]
"""Called as ``on_progress(done, total)`` after each Message download attempt."""


logger: logging.Logger = logging.getLogger(__name__)


@dataclass
class SyncOutcome:
    """What one ``download()`` run did with the listed Messages.

    Attributes:
        listed: Messages ANAF listed for the query.
        already_present: Listed Messages whose ZIP was already on disk.
        downloaded: ZIPs written by this run.
        failed: Message ID to failure reason, for Messages this run could not download.
    """

    listed: int
    already_present: int
    downloaded: list[Path] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)


def _save_zip(content: bytes, file_path: Path) -> Path:
    """Write a ZIP, leaving no partial file behind on failure.

    Args:
        content: The ZIP bytes.
        file_path: Where the ZIP goes.

    Returns:
        Path: ``file_path``.

    Raises:
        OSError: If the ZIP cannot be written.
    """
    # Write then rename: a half-written ZIP would make the next run think the Message is downloaded.
    part_path = file_path.with_name(f"{file_path.name}.part")
    try:
        part_path.write_bytes(content)
        part_path.replace(file_path)
    except OSError:
        with contextlib.suppress(OSError):
            part_path.unlink(missing_ok=True)
        raise
    return file_path


async def _download_messages(
    client: EFacturaClient,
    message_ids: Sequence[str],
    download_dir: Path,
    outcome: SyncOutcome,
    on_progress: ProgressCallback | None,
) -> None:
    """Download Messages concurrently (at most 5 at a time), recording each result in ``outcome``.

    A Message that fails (ANAF, network or disk) is recorded in ``outcome.failed`` and the others carry on.

    Args:
        client: The run's e-Factura client.
        message_ids: Message IDs to download.
        download_dir: Destination directory for the ZIP files.
        outcome: Collects downloaded paths and failure reasons.
        on_progress: Optional ``(done, total)`` callback after each attempt.

    Raises:
        TokenExpiredError: If the OAuth2 token cannot be refreshed.
        TokenStoreError: If a refreshed token cannot be saved.
    """
    semaphore = asyncio.Semaphore(5)
    total = len(message_ids)

    async def download_and_record(message_id: str) -> None:
        """Download one Message, recording the ZIP or the failure reason in ``outcome``."""
        try:
            async with semaphore:
                await asyncio.sleep(0.1)
                content = await client.download_zip(message_id)
            outcome.downloaded.append(_save_zip(content, download_dir / f"{message_id}.zip"))
        except (AnafRequestError, OSError) as e:
            logger.error(f"Message {message_id}: {e}")
            outcome.failed[message_id] = str(e)
        if on_progress:
            on_progress(len(outcome.downloaded) + len(outcome.failed), total)

    await asyncio.gather(*(download_and_record(message_id) for message_id in message_ids))


async def _download(
    client: EFacturaClient,
    download_dir: Path,
    days: int,
    cif: int,
    filter: Filter | None,
    on_progress: ProgressCallback | None,
) -> SyncOutcome:
    """List Messages, then download the missing ones; see ``download()`` for the arguments and errors."""
    messages = await client.list_messages(days, cif, filter)
    missing = [message.id for message in messages if not is_invoice_downloaded(message, download_dir)]
    outcome = SyncOutcome(listed=len(messages), already_present=len(messages) - len(missing))
    if not missing:
        logger.info(f"All {len(messages)} listed message(s) already present in {download_dir}")
        return outcome

    logger.info(f"Downloading {len(missing)} invoices...")
    await _download_messages(client, missing, download_dir, outcome, on_progress)
    logger.info(f"Downloaded {len(outcome.downloaded)} of {len(missing)} missing invoices")
    return outcome


def download(
    days: int = 60,
    cif: int | None = None,
    filter: Filter | None = Filter.P,
    on_progress: ProgressCallback | None = None,
    *,
    token_store: TokenStore,
    storage: StorageSettings,
    auth: AuthSettings,
    efactura: EfacturaSettings,
    retry: RetrySettings,
) -> SyncOutcome:
    """List recent Messages and download the ones not yet on disk.

    Monitoring is not done here: hand the outcome, or the exception, to ``libanaf.sync_report.report_sync``.

    Args:
        days: Number of past days to query for messages. Defaults to 60.
        cif: Company CIF used for filtering. Defaults to ``storage.default_cif``.
        filter: Message filter applied to the list (see ``Filter``).
        on_progress: Optional ``(done, total)`` callback after each Message download attempt.
        token_store: Holds the OAuth token; a refreshed token is saved there.
        storage: Download directory and default CIF.
        auth: OAuth client settings, for the token refresh.
        efactura: e-Factura endpoint URLs.
        retry: Retry policy for the ANAF calls.

    Returns:
        SyncOutcome: Counts of listed and already present Messages, the ZIPs written and the per-Message failures.

    Raises:
        ConfigurationError: If no CIF is given or configured.
        AnafRequestError: If the Message list cannot be fetched.
        TokenExpiredError: If the OAuth2 token cannot be refreshed.
        TokenStoreError: If a refreshed token cannot be saved.
    """
    cif = cif or storage.default_cif
    if cif is None:
        raise ConfigurationError("No CIF given and LIBANAF_STORAGE__DEFAULT_CIF is not set.")
    download_dir = storage.download_dir
    download_dir.mkdir(parents=True, exist_ok=True)

    async def run() -> SyncOutcome:
        async with EFacturaClient(auth, efactura, retry, token_store) as client:
            return await _download(client, download_dir, days, cif, filter, on_progress)

    return asyncio.run(run())
