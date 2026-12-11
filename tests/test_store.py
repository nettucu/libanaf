"""Tests for the download store: the ``dlds/`` layout in one place."""

import shutil
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from libanaf.invoices.store import DownloadStore, document_stem
from libanaf.ubl.ubl_document import parse_ubl_document

FIXTURES = Path(__file__).parent / "fixtures"
XML = FIXTURES / "invoice-simple.xml"


def test_zip_is_saved_under_the_message_id(tmp_path: Path) -> None:
    store = DownloadStore(tmp_path)

    assert not store.has_zip("42")
    assert store.save_zip("42", b"PK") == tmp_path / "42.zip"
    assert store.has_zip("42")
    assert not list(tmp_path.glob("*.part"))


def test_failed_write_leaves_no_file(tmp_path: Path) -> None:
    (tmp_path / "42.zip.part").mkdir()  # writing there raises IsADirectoryError

    with pytest.raises(OSError):
        DownloadStore(tmp_path).save_zip("42", b"PK")
    assert not (tmp_path / "42.zip").exists()


def test_extract_skips_the_signature_and_reports_bad_zips(tmp_path: Path) -> None:
    with zipfile.ZipFile(tmp_path / "7.zip", "w") as archive:
        archive.writestr("100.xml", XML.read_bytes())
        archive.writestr("semnatura_100.xml", b"<sig/>")
    (tmp_path / "bad.zip").write_bytes(b"not a zip")
    store = DownloadStore(tmp_path)

    failed = store.extract()

    assert set(failed) == {tmp_path / "bad.zip"}
    assert store.xmls() == [tmp_path / "7_100.xml"]
    assert store.extract() == failed  # already extracted members are left alone


def test_anaf_pdf_is_named_after_the_document_and_found_without_parsing(tmp_path: Path) -> None:
    xml = tmp_path / "7_100.xml"
    shutil.copy(XML, xml)
    (tmp_path / "7_1000.xml").write_text("<other/>")  # its stem extends 7_100: must not borrow 7_100's PDF
    store = DownloadStore(tmp_path)
    assert store.xmls_without_anaf_pdf() == [tmp_path / "7_100.xml", tmp_path / "7_1000.xml"]

    pdf = store.new_anaf_pdf_path(xml)
    store.save_anaf_pdf(pdf, b"%PDF")

    assert pdf.name == f"7_100_{document_stem(parse_ubl_document(XML))}.pdf"
    with patch("libanaf.invoices.store.parse_ubl_document", side_effect=AssertionError("parsed")):
        assert store.xmls_without_anaf_pdf() == [tmp_path / "7_1000.xml"]


def test_unparsable_xml_gets_its_own_name_and_is_found(tmp_path: Path) -> None:
    xml = tmp_path / "7_100.xml"
    xml.write_text("<broken")
    store = DownloadStore(tmp_path)

    pdf = store.new_anaf_pdf_path(xml)
    pdf.write_bytes(b"%PDF")

    assert pdf == tmp_path / "7_100.pdf"
    assert store.xmls_without_anaf_pdf() == []


def test_local_pdf_is_rendered_once(tmp_path: Path) -> None:
    store = DownloadStore(tmp_path)
    doc = parse_ubl_document(XML)

    with patch("libanaf.invoices.store.render_invoice_pdf", side_effect=lambda d, p: p.write_bytes(b"%PDF")) as render:
        first = store.local_pdf(doc)
        second = store.local_pdf(doc)

    assert first == second == tmp_path / f"{document_stem(doc)}_local.pdf"
    render.assert_called_once()


def test_documents_filter_by_supplier_and_skip_unparsable(tmp_path: Path) -> None:
    for xml in FIXTURES.glob("*.xml"):
        shutil.copy(xml, tmp_path)
    (tmp_path / "zz_broken.xml").write_text("<broken")

    ids = sorted(doc.id for doc in DownloadStore(tmp_path).documents(supplier_name="furnizor a"))

    assert ids == ["INV-0001", "INV-0006"]
