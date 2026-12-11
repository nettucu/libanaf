from pathlib import Path

from libanaf.invoices.client import EFacturaMessage


def is_invoice_downloaded(message: EFacturaMessage, download_dir: Path) -> bool:
    """Check whether a Message's ZIP is already on disk, under any name earlier versions saved it as.

    Args:
        message: A listed Message.
        download_dir: Directory holding the ZIPs.

    Returns:
        bool: ``True`` if one of the expected ZIP names exists.
    """
    possible_filenames = [f"{message.id}.zip", f"{message.id_solicitare}.zip", f"efactura_{message.id_solicitare}.zip"]
    return any((download_dir / filename).exists() for filename in possible_filenames)
