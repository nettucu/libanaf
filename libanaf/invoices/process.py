from __future__ import annotations

import asyncio
import logging
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

import aiofiles
from lxml import etree
from pydantic import ValidationError
from pydantic_xml import ParsingError

from libanaf.auth.tokens import TokenStore
from libanaf.config import AuthSettings, EfacturaSettings, RetrySettings
from libanaf.exceptions import AnafRequestError
from libanaf.invoices.client import EFacturaClient
from libanaf.ubl.ubl_document import parse_ubl_document

if TYPE_CHECKING:
    from rich.progress import Progress

logger: logging.Logger = logging.getLogger(__name__)


def get_pdf_path(xml_path: Path) -> Path:
    """Determine the output PDF path for a given XML invoice file.

    Parses the UBL document at ``xml_path`` to extract a human-friendly
    filename (supplier + number + date).  Falls back to the XML stem with
    a ``.pdf`` extension if parsing fails for any reason.

    Args:
        xml_path: Path to the UBL XML invoice file.

    Returns:
        Path: The resolved output PDF path (same directory as ``xml_path``).
    """
    outfname = xml_path.stem + ".pdf"

    try:
        document = parse_ubl_document(xml_path)

        if document is not None:
            fname = document.tofname()
            outfname = xml_path.stem + "_" + fname + ".pdf"

    except ValidationError as e:
        logger.error(f"Invoice {xml_path}: {e}", exc_info=e)
    except etree.XMLSyntaxError as e:
        logger.error(f"XML Syntax error {xml_path}: {e}", exc_info=e)
    except ParsingError as e:
        logger.error(f"XML Parse error {xml_path}: {e}", exc_info=e)
    except Exception as e:
        logger.error(f"XML UNKNOWN error {xml_path}: {e}", exc_info=e)

    return xml_path.parent / outfname


async def convert_to_pdf(
    client: EFacturaClient,
    xml: Path,
    pdf: Path,
    semaphore: asyncio.Semaphore,
    progress: Progress,
    taskid,
) -> str:
    """Call the ANAF API service to convert an XML invoice to PDF.

    Concurrency is throttled via ``semaphore``.

    Args:
        client: The run's e-Factura client.
        xml: Path to the UBL XML file to convert.
        pdf: Destination path for the generated PDF.
        semaphore: Semaphore limiting concurrent conversions.
        progress: Rich `Progress` instance for reporting.
        taskid: Progress task identifier to advance on success.

    Returns:
        str: ``"SUCCESS: <xml>"`` on success, or a short error description.

    Raises:
        TokenExpiredError: If the OAuth2 token cannot be refreshed.
        TokenStoreError: If a refreshed token cannot be saved.
    """
    async with semaphore:
        await asyncio.sleep(0.5)

        async with aiofiles.open(xml) as f:
            data = await f.read()

        try:
            content = await client.xml2pdf(data)
        except AnafRequestError as e:
            logger.error(f"Error converting {xml}: {e}")
            return f"Error: {e}"

        async with aiofiles.open(pdf, "wb") as pdf_file:
            await pdf_file.write(content)

        progress.update(task_id=taskid, file=xml, advance=1, refresh=True)

    return f"SUCCESS: {xml}"


async def process_invoices_async(
    files_to_process: dict[Path, Path],
    semaphore: asyncio.Semaphore,
    token_store: TokenStore,
    auth: AuthSettings,
    efactura: EfacturaSettings,
    retry: RetrySettings,
) -> None:
    """Process a batch of XML→PDF conversions asynchronously.

    Opens one e-Factura client, then fans out ``convert_to_pdf`` coroutines for every entry in
    ``files_to_process``, using ``semaphore`` to cap concurrent requests.

    Args:
        files_to_process: Mapping of XML source path → PDF destination path.
        semaphore: Semaphore controlling maximum concurrent ANAF API calls.
        token_store: Holds the OAuth token; a refreshed token is saved there.
        auth: OAuth client settings, for the token refresh.
        efactura: e-Factura endpoint URLs.
        retry: Retry policy for the ANAF calls.
    """
    # Local import: rich is in the [cli] extra and `import libanaf` must work without it (moves to the CLI in #6).
    from rich.console import Console
    from rich.progress import BarColumn, MofNCompleteColumn, Progress, SpinnerColumn, TextColumn

    console = Console()

    try:
        async with EFacturaClient(auth, efactura, retry, token_store) as client:
            with Progress(
                SpinnerColumn(),
                MofNCompleteColumn(),
                TextColumn("[progress.description]{task.description}"),
                BarColumn(),
                TextColumn("[progress.percentage]{task.percentage:>3.1f}%"),
                transient=False,
            ) as progress:
                overall_progress = progress.add_task("Overall progress", total=len(files_to_process))
                progress.start_task(overall_progress)

                tasks = [
                    convert_to_pdf(
                        client=client,
                        xml=_xml,
                        pdf=_pdf,
                        semaphore=semaphore,
                        progress=progress,
                        taskid=overall_progress,
                    )
                    for _xml, _pdf in files_to_process.items()
                ]

                results = await asyncio.gather(*tasks, return_exceptions=True)
                logger.debug(f"Processing results = {results}")

        console.print("[bold green]Processed all missing PDFs.[/bold green]")
        logger.info("Processed all missing PDFs.")

    except Exception as e:
        logger.error(f"Unexpected ERROR {e}", exc_info=e, stack_info=True)
        console.print(f"[bold red]An error occurred:[/bold red] {e}")


def _format_xml_file(xml_path: Path) -> None:
    """Pretty-print an XML file using lxml similar to ``xmllint --format``."""
    parser = etree.XMLParser(remove_blank_text=True)

    try:
        tree = etree.parse(str(xml_path), parser=parser)
        tree.write(
            str(xml_path),
            pretty_print=True,
            encoding="utf-8",
            xml_declaration=True,
        )
    except (etree.XMLSyntaxError, OSError) as err:
        logger.warning(f"Failed to format XML file {xml_path}: {err}")


def unzip_invoices(download_dir: Path) -> None:
    """Extract invoice ZIP archives and format any embedded XML files.

    Iterates over all ``*.zip`` files in ``download_dir``, extracting each
    member (except signature files) to a flat location in the same directory,
    prefixing the member filename with the archive stem. Any extracted XML
    file is pretty-printed in-place using lxml.

    Args:
        download_dir: Directory containing the downloaded ZIP archives.
    """
    for zip_file in download_dir.glob("*.zip"):
        try:
            with zipfile.ZipFile(zip_file, "r") as zip_handle:
                for member_info in zip_handle.infolist():
                    if member_info.filename.startswith("semnatura"):
                        continue

                    new_dest = download_dir / (zip_file.stem + "_" + member_info.filename)
                    if not new_dest.exists():
                        logger.info(f"Extracting {member_info.filename} to {new_dest}")
                        extracted = Path(zip_handle.extract(member=member_info, path=download_dir))
                        extracted.rename(new_dest)
                        if new_dest.suffix.lower() == ".xml":
                            _format_xml_file(new_dest)
        except zipfile.BadZipFile as e:
            logger.error(f"Zip File {zip_file} is malformed: {e}. Moving on ...")


def process_invoices(
    token_store: TokenStore,
    *,
    download_dir: Path,
    auth: AuthSettings,
    efactura: EfacturaSettings,
    retry: RetrySettings,
) -> None:
    """Process downloaded invoices: unzip archives and convert XML to PDF.

    Calls ``unzip_invoices`` on ``download_dir`` to
    extract all ZIP files, then converts any XML files without a corresponding
    PDF to PDF via the ANAF API.

    Args:
        token_store: Holds the OAuth token; a refreshed token is saved there.
        download_dir: Directory holding the downloaded ZIPs; XML and PDF files are written there.
        auth: OAuth client settings, for the token refresh.
        efactura: e-Factura endpoint URLs.
        retry: Retry policy for the ANAF calls.
    """
    unzip_invoices(download_dir=download_dir)

    files_to_process: dict[Path, Path] = {}
    for xml_file in download_dir.glob("*.xml"):
        pdf_file: Path = get_pdf_path(xml_file)
        if not pdf_file.exists():
            files_to_process[xml_file] = pdf_file

    semaphore = asyncio.Semaphore(2)
    asyncio.run(process_invoices_async(files_to_process, semaphore, token_store, auth, efactura, retry))
