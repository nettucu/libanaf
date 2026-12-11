"""libanaf — ANAF e-Factura SDK.

Install with ``pip install libanaf`` for library use.
Install with ``pip install libanaf[cli]`` to also get the CLI entry point.

The names in ``__all__`` are the supported interface (ADR 0003): consumers import only from ``libanaf``.
Every other module path is internal and may move without notice.
"""

import logging

from libanaf.auth import EnvFileTokenStore, MemoryTokenStore, OAuthFlow, TokenStore
from libanaf.config import (
    AuthSettings,
    EfacturaSettings,
    NotificationSettings,
    RetrySettings,
    Settings,
    SpvSettings,
    StorageSettings,
    env_file,
    get_settings,
    setup_logging,
)
from libanaf.exceptions import (
    AnafException,
    AnafMessageError,
    AnafRequestError,
    AuthorizationError,
    ConfigurationError,
    SpvSessionError,
    TokenExpiredError,
    TokenStoreError,
)
from libanaf.invoices.client import EFacturaClient, EFacturaMessage
from libanaf.invoices.download import SyncOutcome, download
from libanaf.invoices.process import ProcessOutcome, process_invoices
from libanaf.invoices.product_summary import ProductSummaryRow, build_product_summary_rows, summarize_products
from libanaf.invoices.store import DownloadStore
from libanaf.invoices.summary import SummaryRow, build_summary_rows, summarize_invoices
from libanaf.spv.archive import ArchiveResult, download_new
from libanaf.spv.client import SpvClient, SpvMessage, SpvMessageList
from libanaf.spv.session import CookieJarSession, SpvSession, parse_cookies
from libanaf.sync_report import report_process, report_sync
from libanaf.types import Filter
from libanaf.ubl.credit_note import CreditNote
from libanaf.ubl.invoice import Invoice
from libanaf.ubl.ubl_document import UBLDocument, parse_ubl_document

__all__ = [
    # Auth
    "OAuthFlow",
    "TokenStore",
    "EnvFileTokenStore",
    "MemoryTokenStore",
    # Config: loaders are for consumers only (ADR 0002)
    "Settings",
    "AuthSettings",
    "EfacturaSettings",
    "NotificationSettings",
    "RetrySettings",
    "SpvSettings",
    "StorageSettings",
    "env_file",
    "get_settings",
    "setup_logging",
    # Exceptions
    "AnafException",
    "AnafRequestError",
    "AnafMessageError",
    "AuthorizationError",
    "TokenExpiredError",
    "SpvSessionError",
    "ConfigurationError",
    "TokenStoreError",
    # Types
    "Filter",
    # e-Factura
    "EFacturaClient",
    "EFacturaMessage",
    "download",
    "SyncOutcome",
    "process_invoices",
    "ProcessOutcome",
    "report_sync",
    "report_process",
    "DownloadStore",
    # Summary
    "SummaryRow",
    "build_summary_rows",
    "summarize_invoices",
    # Product summary
    "ProductSummaryRow",
    "build_product_summary_rows",
    "summarize_products",
    # SPV
    "SpvClient",
    "SpvMessage",
    "SpvMessageList",
    "SpvSession",
    "CookieJarSession",
    "parse_cookies",
    "download_new",
    "ArchiveResult",
    # UBL models
    "Invoice",
    "CreditNote",
    "UBLDocument",
    "parse_ubl_document",
]

log = logging.getLogger(__name__)
log.addHandler(logging.NullHandler())
