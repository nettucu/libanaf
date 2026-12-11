from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest
import typer

from libanaf.cli.invoices.show import _format_qty, get_supplier_str, show
from libanaf.invoices.common import DateValidationError, format_money, format_percent


@patch("libanaf.cli.invoices.show.DownloadStore")
@patch("libanaf.cli.invoices.show.display_documents_pdf_style")
def test_show_invoices(mock_display_docs, mock_store):
    """Test that show calls dependencies with correct arguments."""
    ctx = MagicMock()
    ctx.obj.storage.download_dir = "/tmp"
    documents = mock_store.return_value.documents
    documents.return_value = [MagicMock()]

    show(
        ctx,
        invoice_number="INV-001",
        supplier_name="Supplier",
        start_date=datetime(2025, 1, 1),
        end_date=datetime(2025, 1, 31),
    )

    mock_store.assert_called_once_with("/tmp")
    documents.assert_called_once_with("INV-001", "Supplier", datetime(2025, 1, 1).date(), datetime(2025, 1, 31).date())
    mock_display_docs.assert_called_once_with(documents.return_value)


def test_show_invoices_no_filters():
    """Test that show exits if no filters are provided."""
    with pytest.raises(typer.Exit):
        show(MagicMock(), None, None, None, None)


@patch("libanaf.cli.invoices.show.ensure_date_range")
def test_show_invoices_date_validation_error(mock_ensure_date_range):
    """Test that show handles DateValidationError."""
    mock_ensure_date_range.side_effect = DateValidationError("both_required")
    with pytest.raises(typer.Exit):
        show(MagicMock(), None, None, datetime(2025, 1, 1), None)


def test_format_money():
    """Test the format_money function."""
    assert format_money(1234.56, "RON") == "1,234.56 RON"
    assert format_money(None, "RON") == ""


def test_format_qty():
    """Test the _format_qty function."""
    assert _format_qty(1234.56) == "1,234.56"
    assert _format_qty(None) == ""


def test_format_percent():
    """Test the format_percent function."""
    assert format_percent(19.0) == "19%"
    assert format_percent(None) == "0%"


def test_get_supplier_str():
    """Test the get_supplier_str function."""
    mock_party = MagicMock()
    mock_party.get_display_str.return_value = {"formatted": "Formatted Name"}
    assert get_supplier_str(mock_party) == "Formatted Name"
