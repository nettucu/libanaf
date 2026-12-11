import asyncio
import contextlib
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from authlib.oauth2.rfc6749.errors import OAuth2Error
from httpx import AsyncClient, Response

from libanaf.auth import AnafAuthClient
from libanaf.config import get_settings
from libanaf.exceptions import AnafRequestError, TokenExpiredError
from libanaf.invoices._retry import anaf_retrying
from libanaf.invoices.list import fetch_invoice_list
from libanaf.types import Filter

ProgressCallback = Callable[[int, int], None]
"""Called as ``on_progress(done, total)`` after each Message download attempt."""


def is_invoice_downloaded(message: dict[str, str], download_dir: Path) -> bool:
    """Check whether an invoice archive is already present on disk.

    Args:
        message: Raw message dict from the ANAF API (must contain ``"id"`` and
            ``"id_solicitare"`` keys).
        download_dir: Directory to check for existing ZIP files.

    Returns:
        bool: ``True`` if any of the expected archive filenames already exist.
    """
    message_id: str = message["id"]
    id_solicitare: str = message["id_solicitare"]
    possible_filenames = [f"{message_id}.zip", f"{id_solicitare}.zip", f"efactura_{id_solicitare}.zip"]
    return any((download_dir / filename).exists() for filename in possible_filenames)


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


async def download_invoice(
    client: AsyncClient, message_id: str, download_dir: Path, semaphore: asyncio.Semaphore
) -> Path:
    """Download a single invoice archive by Message ID.

    Issues a GET request to the ANAF download endpoint for ``message_id`` and
    writes the ZIP to ``download_dir``. Concurrency is throttled via ``semaphore``.

    Args:
        client: Initialized ``httpx.AsyncClient`` (OAuth2-enabled) to make requests.
        message_id: The Message ID to download.
        download_dir: Directory where the downloaded ZIP file is saved.
        semaphore: Semaphore limiting the number of concurrent downloads.

    Returns:
        Path: The path to the saved ZIP.

    Raises:
        AnafRequestError: If the request fails after retries or ANAF answers with an error payload.
        TokenExpiredError: If the OAuth2 token cannot be refreshed.
        OSError: If saving the ZIP fails; no partial ZIP is left behind.
    """
    settings = get_settings()

    async with semaphore:
        await asyncio.sleep(0.1)
        url: str = f"{settings.efactura.download_url}?id={message_id}"
        logger.info(f"Requesting invoice download from ANAF: GET {url}")

        response: Response | None = None
        try:
            async for attempt in anaf_retrying(settings.retry, logger):
                with attempt:
                    response = await client.get(url)
                    logger.info(f"ANAF response: {response.status_code} {response.reason_phrase} for {url}")
                    response.raise_for_status()
        except OAuth2Error as e:
            raise TokenExpiredError(f"ANAF OAuth2 token is expired and cannot be refreshed: {e}") from e
        except Exception as e:
            raise AnafRequestError(f"Failed to download after retries: {e}") from e

        if response is None:
            raise AnafRequestError(f"No response for {url}")

        content_type = response.headers.get("content-type", "")
        if any(s in content_type for s in ("application/json", "text/plain")):
            try:
                reason = response.json().get("eroare", response.text)
            except ValueError:
                reason = response.text
            raise AnafRequestError(f"ANAF refused the download: {reason}")

        file_path: Path = download_dir / f"{message_id}.zip"
        # Write then rename: a half-written ZIP would make the next run think the Message is downloaded.
        part_path = file_path.with_name(f"{file_path.name}.part")
        try:
            part_path.write_bytes(response.content)
            part_path.replace(file_path)
        except OSError:
            with contextlib.suppress(OSError):
                part_path.unlink(missing_ok=True)
            raise
        return file_path


async def _download_messages(
    message_ids: Sequence[str], download_dir: Path, outcome: SyncOutcome, on_progress: ProgressCallback | None
) -> None:
    """Download Messages concurrently (at most 5 at a time), recording each result in ``outcome``.

    A Message that fails (ANAF, network or disk) is recorded in ``outcome.failed`` and the others carry on.

    Args:
        message_ids: Message IDs to download.
        download_dir: Destination directory for the ZIP files.
        outcome: Collects downloaded paths and failure reasons.
        on_progress: Optional ``(done, total)`` callback after each attempt.

    Raises:
        TokenExpiredError: If the OAuth2 token cannot be refreshed.
    """
    settings = get_settings()
    semaphore = asyncio.Semaphore(5)
    total = len(message_ids)
    auth_client = AnafAuthClient(
        client_id=settings.auth.client_id,
        client_secret=settings.auth.client_secret,
        auth_url=settings.auth.auth_url,
        token_url=settings.auth.token_url,
        redirect_uri=settings.auth.redirect_uri,
        access_token=settings.connection.access_token,
        refresh_token=settings.connection.refresh_token,
        cert_file=settings.connection.tls_cert_file,
        key_file=settings.connection.tls_key_file,
    )

    async def download_and_record(client: AsyncClient, message_id: str) -> None:
        """Download one Message, recording the ZIP or the failure reason in ``outcome``."""
        try:
            outcome.downloaded.append(await download_invoice(client, message_id, download_dir, semaphore))
        except (AnafRequestError, OSError) as e:
            logger.error(f"Message {message_id}: {e}")
            outcome.failed[message_id] = str(e)
        if on_progress:
            on_progress(len(outcome.downloaded) + len(outcome.failed), total)

    async with auth_client.get_client() as client:
        await asyncio.gather(*(download_and_record(client, message_id) for message_id in message_ids))


async def _download(
    days: int | None, cif: int | None, filter: Filter | None, on_progress: ProgressCallback | None
) -> SyncOutcome:
    """List Messages, then download the missing ones; see ``download()`` for the arguments and errors."""
    download_dir = get_settings().storage.download_dir
    download_dir.mkdir(parents=True, exist_ok=True)

    data = await fetch_invoice_list(days, cif, filter)
    messages = data.get("mesaje", [])
    if not isinstance(messages, list):
        messages = []
    logger.info(f"ANAF returned {len(messages)} message(s) for download check")

    missing = [message["id"] for message in messages if not is_invoice_downloaded(message, download_dir)]
    outcome = SyncOutcome(listed=len(messages), already_present=len(messages) - len(missing))
    if not missing:
        logger.info(f"All {len(messages)} listed message(s) already present in {download_dir}")
        return outcome

    logger.info(f"Downloading {len(missing)} invoices...")
    await _download_messages(missing, download_dir, outcome, on_progress)
    logger.info(f"Downloaded {len(outcome.downloaded)} of {len(missing)} missing invoices")
    return outcome


def download(
    days: int | None = 60,
    cif: int | None = None,
    filter: Filter | None = Filter.P,
    on_progress: ProgressCallback | None = None,
) -> SyncOutcome:
    """List recent Messages and download the ones not yet on disk.

    Monitoring is not done here: hand the outcome, or the exception, to ``libanaf.sync_report.report_sync``.

    Args:
        days: Number of past days to query for messages. Defaults to 60.
        cif: Company CIF used for filtering. Defaults to ``settings.storage.default_cif``.
        filter: Message filter applied to the list (see ``Filter``).
        on_progress: Optional ``(done, total)`` callback after each Message download attempt.

    Returns:
        SyncOutcome: Counts of listed and already present Messages, the ZIPs written and the per-Message failures.

    Raises:
        ConfigurationError: If no CIF is given or configured.
        AnafRequestError: If the Message list cannot be fetched.
        TokenExpiredError: If the OAuth2 token cannot be refreshed.
    """
    return asyncio.run(_download(days, cif, filter, on_progress))
