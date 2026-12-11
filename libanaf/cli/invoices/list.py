"""CLI command for listing invoices from the ANAF API."""

import asyncio
import logging
from collections.abc import Sequence
from datetime import datetime
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from libanaf.auth import EnvFileTokenStore
from libanaf.config import Settings, env_file
from libanaf.exceptions import AnafException
from libanaf.invoices.client import EFacturaClient, EFacturaMessage
from libanaf.types import Filter

console = Console()
logger = logging.getLogger(__name__)


def invoices_list(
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
    """Get the list of available invoices."""
    settings: Settings = ctx.obj
    cif = cif or settings.storage.default_cif
    if cif is None:
        typer.secho("No CIF given and LIBANAF_STORAGE__DEFAULT_CIF is not set.", fg=typer.colors.RED)
        raise typer.Exit(code=2)
    typer.echo(f"Starting invoice list for the last {days} days for CIF: {cif} and filter {filter}")

    async def fetch() -> list[EFacturaMessage]:
        store = EnvFileTokenStore(env_file())
        async with EFacturaClient(settings.auth, settings.efactura, settings.retry, store) as client:
            return await client.list_messages(days, cif, filter)

    try:
        display_invoices(asyncio.run(fetch()))
    except AnafException as e:
        typer.secho(str(e), fg=typer.colors.RED)
        raise typer.Exit(code=1)


def display_invoices(messages: Sequence[EFacturaMessage]) -> None:
    """Render the ANAF invoice message list in a Rich table.

    Args:
        messages: The listed Messages.
    """
    table = Table(title="Lista Mesaje Disponibile", title_justify="left")
    table.add_column("Data Creare", justify="center")
    table.add_column("Id Solicitare", justify="center")
    table.add_column("Id Incarcare", justify="center")
    table.add_column("CIF Emitent", justify="center")
    table.add_column("Tip", justify="center")
    table.add_column("Id", justify="center")

    for mesaj in messages:
        data_creare = datetime.strptime(mesaj.data_creare, "%Y%m%d%H%M").strftime("%Y-%m-%d %H:%M:%S")

        id_incarcare: str = ""
        cif_emitent: str = ""
        details_parts = mesaj.detalii.split()
        for part in details_parts:
            if part.startswith("id_incarcare="):
                id_incarcare = part.split("=")[1]
            if part.startswith("cif_emitent="):
                cif_emitent = part.split("=")[1]

        table.add_row(data_creare, mesaj.id_solicitare, id_incarcare, cif_emitent, mesaj.tip, mesaj.id)

    console.print(table)
