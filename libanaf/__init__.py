"""libanaf — ANAF e-Factura SDK.

Install with ``pip install libanaf`` for library use.
Install with ``pip install libanaf[cli]`` to also get the CLI entry point.
"""

import logging

from libanaf.auth import EnvFileTokenStore, MemoryTokenStore, OAuthFlow, TokenStore
from libanaf.config import get_settings
from libanaf.exceptions import AnafException, AnafRequestError, AuthorizationError
from libanaf.invoices.client import EFacturaClient, EFacturaMessage
from libanaf.invoices.download import download
from libanaf.invoices.process import process_invoices
from libanaf.invoices.product_summary import ProductSummaryRow, build_product_summary_rows, summarize_products
from libanaf.invoices.query import collect_documents
from libanaf.invoices.summary import SummaryRow, build_summary_rows, summarize_invoices
from libanaf.types import Filter
from libanaf.ubl.credit_note import CreditNote
from libanaf.ubl.invoice import Invoice
from libanaf.ubl.ubl_document import parse_ubl_document

__all__ = [
    # Auth
    "OAuthFlow",
    "TokenStore",
    "EnvFileTokenStore",
    "MemoryTokenStore",
    # Config
    "get_settings",
    # Exceptions
    "AnafException",
    "AnafRequestError",
    "AuthorizationError",
    # Types
    "Filter",
    # Invoice API
    "EFacturaClient",
    "EFacturaMessage",
    "download",
    "process_invoices",
    "collect_documents",
    # Summary
    "SummaryRow",
    "build_summary_rows",
    "summarize_invoices",
    # Product summary
    "ProductSummaryRow",
    "build_product_summary_rows",
    "summarize_products",
    # UBL models
    "Invoice",
    "CreditNote",
    "parse_ubl_document",
]

log = logging.getLogger(__name__)
log.addHandler(logging.NullHandler())
