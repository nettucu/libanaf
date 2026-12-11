from pathlib import Path

import pytest

from libanaf.invoices._utils import is_invoice_downloaded
from libanaf.invoices.client import EFacturaMessage

MESSAGE = EFacturaMessage(id="123", id_solicitare="456", cif="1", data_creare="202612110900", tip="T", detalii="")


@pytest.mark.parametrize("name", ["123.zip", "456.zip", "efactura_456.zip"])
def test_is_invoice_downloaded_true(tmp_path: Path, name: str):
    """Any of the names earlier versions saved the ZIP under counts as downloaded."""
    (tmp_path / name).touch()
    assert is_invoice_downloaded(MESSAGE, tmp_path) is True


def test_is_invoice_downloaded_false(tmp_path: Path):
    """No ZIP on disk means not downloaded."""
    assert is_invoice_downloaded(MESSAGE, tmp_path) is False
