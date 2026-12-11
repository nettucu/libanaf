"""CLI command for downloading invoices from the ANAF API."""

import logging
from typing import Annotated

import typer
from rich.console import Console
from rich.progress import BarColumn, MofNCompleteColumn, Progress, SpinnerColumn, TextColumn

from libanaf.auth import EnvFileTokenStore
from libanaf.config import Settings, env_file
from libanaf.exceptions import ConfigurationError, TokenExpiredError
from libanaf.invoices.download import SyncOutcome, download
from libanaf.sync_report import report_sync
from libanaf.types import Filter

logger = logging.getLogger(__name__)
console = Console()


def _print_result(result: SyncOutcome | Exception) -> None:
    """Render the run's outcome or the exception that ended it.

    Args:
        result: The ``SyncOutcome`` of the run, or the exception ``download()`` raised.
    """
    if isinstance(result, TokenExpiredError):
        console.print("❌ [bold red]ANAF token expired:[/bold red] run 'libanaf auth' to re-authorize.")
    elif isinstance(result, ConfigurationError):
        console.print(f"⚙️  [bold red]Configuration error:[/bold red] {result}")
    elif isinstance(result, Exception):
        console.print(f"❌ [bold red]Download failed:[/bold red] {result}")
    else:
        console.print(
            f"📥 Listed {result.listed}, already present {result.already_present}, "
            f"downloaded {len(result.downloaded)}, failed {len(result.failed)}."
        )
        for message_id, reason in result.failed.items():
            console.print(f"⚠️  [yellow]{message_id}[/yellow]: {reason}")


def invoices_download(
    ctx: typer.Context,
    days: Annotated[
        int,
        typer.Argument(
            help="Numărul de zile pentru care se face interogarea, format numeric, valorile acceptate de la 1 la 60"
        ),
    ] = 30,
    cif: Annotated[
        int | None,
        typer.Argument(
            help="CIF-ul (numeric) pentru care se doreste sa se obtina lista de mesaje disponibile; "
            "implicit LIBANAF_STORAGE__DEFAULT_CIF"
        ),
    ] = None,
    filter: Annotated[
        Filter | None,
        typer.Option(help="Parametru folosit pentru filtrarea mesajelor. Valorile acceptate sunt: E, T, P, R"),
    ] = Filter.P,
) -> None:
    """Download missing invoices and store them locally.

    Exit codes: 0 when the run completed (some Messages may have failed, see the warnings),
    1 when it failed (network, ANAF, token expired), 2 on a configuration error.
    """
    settings: Settings = ctx.obj
    logger.info(f"Starting invoice download for the last {days} days for CIF: {cif} and filter {filter}")
    result: SyncOutcome | Exception
    with Progress(
        SpinnerColumn(),
        MofNCompleteColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        transient=True,
        console=console,
    ) as progress:
        task = progress.add_task("Downloading invoices", total=None)
        try:
            result = download(
                days,
                cif,
                filter,
                lambda done, total: progress.update(task, completed=done, total=total),
                token_store=EnvFileTokenStore(env_file()),
                storage=settings.storage,
                auth=settings.auth,
                efactura=settings.efactura,
                retry=settings.retry,
            )
        except Exception as e:
            result = e
    _print_result(result)
    raise typer.Exit(report_sync(result, settings.notification, settings.state.state_file))
