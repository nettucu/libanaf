"""Persistent failure counter for sync runs.

Tracks consecutive Sync failures across systemd invocations by storing
state in a small JSON file.  Auth failures (token expired) are handled
separately and do not use this counter.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class SyncState:
    """Mutable state persisted between sync runs."""

    sync_failures: int = 0
    alerted: bool = False  # the threshold alert for the current streak was sent


def _load(path: Path) -> SyncState:
    try:
        if path.exists():
            raw = json.loads(path.read_text())
            # "network_failures" is the key written before the rename to Sync failure.
            return SyncState(
                sync_failures=int(raw.get("sync_failures", raw.get("network_failures", 0))),
                alerted=bool(raw.get("alerted", False)),
            )
    except Exception as exc:
        logger.warning(f"Could not read sync state file {path}: {exc}")
    return SyncState()


def _save(path: Path, state: SyncState) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(state), indent=2))
    except Exception as exc:
        logger.warning(f"Could not write sync state file {path}: {exc}")


def record_sync_failure(state_file: Path, threshold: int) -> tuple[int, bool]:
    """Increment the consecutive Sync failure count and decide whether to alert.

    The alert is due once per streak: on the first failure with the count at or past *threshold*,
    which also covers a counter that was already past it (lowered threshold, older state file).

    Args:
        state_file: Path to the JSON state file.
        threshold: Consecutive failures at which the alert is due.

    Returns:
        tuple[int, bool]: The consecutive failure count after this failure, and whether to send the alert now.
    """
    state = _load(state_file)
    state.sync_failures += 1
    alert_due = state.sync_failures >= threshold and not state.alerted
    state.alerted = state.alerted or alert_due
    _save(state_file, state)
    logger.warning(f"Sync failure #{state.sync_failures} recorded (threshold: {threshold})")
    return state.sync_failures, alert_due


def record_success(state_file: Path) -> None:
    """Reset the consecutive Sync failure count after a successful sync.

    Args:
        state_file: Path to the JSON state file.
    """
    state = _load(state_file)
    if state.sync_failures > 0:
        logger.info(f"Sync succeeded; resetting failure counter (was {state.sync_failures})")
        _save(state_file, SyncState())
