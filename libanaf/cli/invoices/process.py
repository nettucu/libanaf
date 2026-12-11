"""CLI command for processing downloaded invoice ZIPs."""

import logging

import typer

from libanaf.auth import EnvFileTokenStore
from libanaf.config import Settings, env_file
from libanaf.invoices.process import process_invoices

logger = logging.getLogger(__name__)


def invoices_process(ctx: typer.Context) -> None:
    """Process all invoices in the download folder:
    1. Unzips the files and extract the XML of the invoices
    2. Uses the ANAF API to convert the files to PDF
    """
    settings: Settings = ctx.obj
    logger.info("Starting processing ...")
    process_invoices(
        EnvFileTokenStore(env_file()),
        download_dir=settings.storage.download_dir,
        auth=settings.auth,
        efactura=settings.efactura,
        retry=settings.retry,
    )
