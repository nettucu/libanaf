"""The local download store: the one module that knows how ``dlds/`` is laid out.

Layout, flat in the store's root:

- ``{message_id}.zip``: a Message as ANAF delivered it.
- ``{zip_stem}_{member}``: the ZIP's members, extracted; ``semnatura*`` (ANAF's signature) is skipped.
- ``{xml_stem}_{document_stem}.pdf``: ANAF's ``xml2pdf`` rendering of an XML (``{xml_stem}.pdf`` when the XML did
  not parse at the time).
- ``{document_stem}_local.pdf``: libanaf's own rendering of a document.

``document_stem`` is ``{supplier}_{issue date}_{number}_{payable amount}``.
"""

from __future__ import annotations

import bisect
import contextlib
import logging
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

from lxml import etree

from libanaf.invoices.common import normalize_date
from libanaf.invoices.pdf_render import render_invoice_pdf
from libanaf.ubl.credit_note import CreditNote
from libanaf.ubl.invoice import Invoice
from libanaf.ubl.ubl_document import UBLDocument, parse_ubl_document
from libanaf.utils import sanitize_file_name

logger = logging.getLogger(__name__)

DocumentType = Invoice | CreditNote
DateLike = date | datetime | None


def document_stem(doc: UBLDocument) -> str:
    """Build the human-friendly file stem for a document: supplier, issue date, number and payable amount.

    Raises:
        ValueError: If the supplier has neither a name nor a registration name.
    """
    party = doc.accounting_supplier_party.party
    supplier = (
        party.party_name.name
        if party.party_name and party.party_name.name
        else party.party_legal_entity.registration_name
    )
    if not supplier:
        raise ValueError(f"Supplier name is missing for document ID: {doc.id}")
    amount = f"{doc.legal_monetary_total.payable_amount:.2f}"
    return sanitize_file_name(supplier, str(doc.issue_date), doc.id, glue="_") + "_" + amount


class DownloadStore:
    """The downloaded Messages, their extracted XMLs and the PDFs made from them, in one directory."""

    def __init__(self, root: Path) -> None:
        self.root = root

    # --- ZIPs ---

    def zip_path(self, message_id: str) -> Path:
        """Where a Message's ZIP is stored."""
        return self.root / f"{message_id}.zip"

    def has_zip(self, message_id: str) -> bool:
        """Whether a Message's ZIP is already stored."""
        return self.zip_path(message_id).exists()

    def save_zip(self, message_id: str, content: bytes) -> Path:
        """Store a Message's ZIP, leaving no partial file behind on failure.

        Raises:
            OSError: If the ZIP cannot be written.
        """
        path = self.zip_path(message_id)
        _write_atomic(path, content)
        return path

    def extract(self) -> dict[Path, str]:
        """Extract every ZIP's members not yet extracted and pretty-print the XMLs.

        Returns:
            dict[Path, str]: ZIP path to failure reason, for archives that could not be extracted.
        """
        failed: dict[Path, str] = {}
        for zip_file in self.root.glob("*.zip"):
            try:
                with zipfile.ZipFile(zip_file, "r") as archive:
                    for member in archive.infolist():
                        if member.filename.startswith("semnatura"):
                            continue
                        dest = self.root / f"{zip_file.stem}_{member.filename}"
                        if dest.exists():
                            continue
                        logger.info(f"Extracting {member.filename} to {dest}")
                        Path(archive.extract(member=member, path=self.root)).rename(dest)
                        if dest.suffix.lower() == ".xml":
                            _format_xml(dest)
            except (zipfile.BadZipFile, OSError) as e:
                logger.error(f"Zip File {zip_file} could not be extracted: {e}. Moving on ...")
                failed[zip_file] = f"{type(e).__name__}: {e}"
        return failed

    # --- XMLs and ANAF PDFs ---

    def xmls(self) -> list[Path]:
        """The extracted XMLs, sorted by name."""
        return sorted(self.root.glob("*.xml"))

    def xmls_without_anaf_pdf(self) -> list[Path]:
        """The extracted XMLs that have no ANAF PDF yet; found by name, without parsing any XML."""
        pdfs = sorted(p.name for p in self.root.glob("*.pdf"))

        def has_pdf(xml: Path) -> bool:
            prefix = f"{xml.stem}_"
            i = bisect.bisect_left(pdfs, prefix)  # first name >= prefix: the only candidate for a prefix match
            return f"{xml.stem}.pdf" in pdfs or (i < len(pdfs) and pdfs[i].startswith(prefix))

        return [xml for xml in self.xmls() if not has_pdf(xml)]

    def new_anaf_pdf_path(self, xml: Path) -> Path:
        """Where to store the ANAF PDF of an XML: named after the document, or after the XML if it does not parse."""
        try:
            doc = parse_ubl_document(xml)
            if isinstance(doc, DocumentType):
                return xml.with_name(f"{xml.stem}_{document_stem(doc)}.pdf")
        except Exception as e:
            # The UBL parser raises pydantic, lxml and ValueError errors; any of them means "name it after the XML".
            logger.error(f"Invoice {xml}: {e}", exc_info=e)
        return xml.with_suffix(".pdf")

    def save_anaf_pdf(self, path: Path, content: bytes) -> None:
        """Store an ANAF PDF, leaving no partial file behind on failure (a partial PDF would be taken as done).

        Raises:
            OSError: If the PDF cannot be written.
        """
        _write_atomic(path, content)

    # --- Documents and local PDFs ---

    def documents(
        self,
        invoice_number: str | None = None,
        supplier_name: str | None = None,
        start_date: DateLike = None,
        end_date: DateLike = None,
    ) -> list[DocumentType]:
        """Parse the stored XMLs (in parallel) and return the documents matching every given filter.

        An XML that does not parse is logged and skipped.

        Args:
            invoice_number: Case-insensitive substring of the document number.
            supplier_name: Case-insensitive substring of the supplier's name or registration name.
            start_date: Earliest issue date, inclusive.
            end_date: Latest issue date, inclusive.
        """
        start, end = normalize_date(start_date), normalize_date(end_date)

        def match(xml: Path) -> DocumentType | None:
            try:
                doc = parse_ubl_document(xml)
            except Exception as exc:
                logger.error("❌ Skipping %s, parse error: %s", xml, exc)
                return None
            if not isinstance(doc, DocumentType):
                return None
            if (start and doc.issue_date < start) or (end and doc.issue_date > end):
                return None
            if invoice_number and invoice_number.lower() not in doc.id.lower():
                return None
            if supplier_name:
                party = doc.accounting_supplier_party.party
                names = [
                    party.party_name.name if party.party_name else None,
                    party.party_legal_entity.registration_name if party.party_legal_entity else None,
                ]
                if not any(n and supplier_name.lower() in n.lower() for n in names):
                    return None
            return doc

        with ThreadPoolExecutor(max_workers=8) as executor:
            return [doc for doc in executor.map(match, self.xmls()) if doc is not None]

    def local_pdf_path(self, doc: DocumentType) -> Path:
        """Where libanaf's own rendering of a document is stored; named after the document ID if it has no supplier."""
        try:
            stem = document_stem(doc)
        except ValueError:
            stem = doc.id
        return self.root / f"{stem}_local.pdf"

    def local_pdf(self, doc: DocumentType) -> Path:
        """Return the local PDF of a document, rendering it first if it is not stored yet."""
        path = self.local_pdf_path(doc)
        if path.exists():
            logger.debug(f"Using stored local PDF: {path}")
        else:
            logger.debug(f"Rendering local PDF: {path}")
            render_invoice_pdf(doc, path)
        return path


def _write_atomic(path: Path, content: bytes) -> None:
    """Write then rename, so a failed write leaves no file that looks complete."""
    part = path.with_name(f"{path.name}.part")
    try:
        part.write_bytes(content)
        part.replace(path)
    except OSError:
        with contextlib.suppress(OSError):
            part.unlink(missing_ok=True)
        raise


def _format_xml(xml: Path) -> None:
    """Pretty-print an XML file in place, like ``xmllint --format``."""
    try:
        tree = etree.parse(str(xml), parser=etree.XMLParser(remove_blank_text=True))
        tree.write(str(xml), pretty_print=True, encoding="utf-8", xml_declaration=True)
    except (etree.XMLSyntaxError, OSError) as err:
        logger.warning(f"Failed to format XML file {xml}: {err}")
