from __future__ import annotations

import asyncio
import logging
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import aiofiles
from lxml import etree
from pydantic import ValidationError
from pydantic_xml import ParsingError

from libanaf.auth.tokens import TokenStore
from libanaf.config import AuthSettings, EfacturaSettings, RetrySettings
from libanaf.exceptions import AnafRequestError
from libanaf.invoices.client import EFacturaClient
from libanaf.ubl.ubl_document import parse_ubl_document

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


def unzip_invoices(download_dir: Path) -> dict[Path, str]:
    """Extract invoice ZIP archives and format any embedded XML files.

    Iterates over all ``*.zip`` files in ``download_dir``, extracting each
    member (except signature files) to a flat location in the same directory,
    prefixing the member filename with the archive stem. Any extracted XML
    file is pretty-printed in-place using lxml.

    Args:
        download_dir: Directory containing the downloaded ZIP archives.

    Returns:
        dict[Path, str]: ZIP path to failure reason, for archives that could not be extracted.
    """
    failed: dict[Path, str] = {}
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
        except (zipfile.BadZipFile, OSError) as e:
            logger.error(f"Zip File {zip_file} could not be extracted: {e}. Moving on ...")
            failed[zip_file] = f"{type(e).__name__}: {e}"
    return failed


async def _convert(client: EFacturaClient, xml: Path, pdf: Path, semaphore: asyncio.Semaphore) -> None:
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
    # Write then rename: a half-written PDF would make the next run skip this XML.
    part = pdf.with_name(f"{pdf.name}.part")
    try:
        async with aiofiles.open(part, "wb") as pdf_file:
            await pdf_file.write(content)
        part.replace(pdf)
    except OSError:
        part.unlink(missing_ok=True)
        raise


async def _convert_all(
    client: EFacturaClient,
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
            await _convert(client, xml, pdf, semaphore)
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
    outcome = ProcessOutcome(failed=unzip_invoices(download_dir=download_dir))

    files_to_process: dict[Path, Path] = {}
    for xml_file in download_dir.glob("*.xml"):
        pdf_file: Path = get_pdf_path(xml_file)
        if pdf_file.exists():
            outcome.already_converted += 1
        else:
            files_to_process[xml_file] = pdf_file

    if files_to_process:

        async def run() -> None:
            async with EFacturaClient(auth, efactura, retry, token_store) as client:
                await _convert_all(client, files_to_process, outcome, on_progress)

        try:
            asyncio.run(run())
        except ExceptionGroup as group:
            # TaskGroup wraps the error that ended the run (token refresh or save); raise it as is.
            raise group.exceptions[0] from None
    return outcome
