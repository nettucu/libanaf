"""CLI command for processing downloaded invoice ZIPs."""

import logging

import typer
from rich.console import Console
from rich.progress import BarColumn, MofNCompleteColumn, Progress, SpinnerColumn, TextColumn

from libanaf.auth import EnvFileTokenStore
from libanaf.config import Settings, env_file
from libanaf.exceptions import TokenExpiredError
from libanaf.invoices.process import ProcessOutcome, process_invoices
from libanaf.sync_report import report_process

logger = logging.getLogger(__name__)
console = Console()


def _print_result(result: ProcessOutcome | Exception) -> None:
    """Render the run's outcome or the exception that ended it.

    Args:
        result: The ``ProcessOutcome`` of the run, or the exception ``process_invoices()`` raised.
    """
    if isinstance(result, TokenExpiredError):
        console.print("❌ [bold red]ANAF token expired:[/bold red] run 'libanaf auth' to re-authorize.")
    elif isinstance(result, Exception):
        console.print(f"❌ [bold red]Processing failed:[/bold red] {result}")
    else:
        console.print(
            f"📄 Converted {len(result.converted)}, already converted {result.already_converted}, "
            f"failed {len(result.failed)}."
        )
        for path, reason in result.failed.items():
            console.print(f"⚠️  [yellow]{path.name}[/yellow]: {reason}")


def invoices_process(ctx: typer.Context) -> None:
    """Process all invoices in the download folder:
    1. Unzips the files and extract the XML of the invoices
    2. Uses the ANAF API to convert the files to PDF

    Exit codes: 0 when every XML has its PDF, 1 when a file failed or the run failed (network, ANAF,
    token expired), 2 on a configuration error.
    """
    settings: Settings = ctx.obj
    logger.info("Starting processing ...")
    result: ProcessOutcome | Exception
    with Progress(
        SpinnerColumn(),
        MofNCompleteColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        transient=True,
        console=console,
    ) as progress:
        task = progress.add_task("Converting invoices to PDF", total=None)
        try:
            result = process_invoices(
                EnvFileTokenStore(env_file()),
                download_dir=settings.storage.download_dir,
                auth=settings.auth,
                efactura=settings.efactura,
                retry=settings.retry,
                on_progress=lambda done, total: progress.update(task, completed=done, total=total),
            )
        except Exception as e:
            result = e
    _print_result(result)
    raise typer.Exit(report_process(result, settings.notification))
