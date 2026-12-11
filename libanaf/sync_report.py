"""Turn the result of an ``invoices download`` or ``invoices process`` run into alerts and an exit code.

The one place that owns the Sync failure counter and the alerts, so ``download()`` and ``process_invoices()`` stay
free of monitoring. Counter and alerts stay inert until ``LIBANAF_NOTIFICATION__EMAIL_TO`` is set.
"""

from __future__ import annotations

import logging
from pathlib import Path

from libanaf import notifications
from libanaf.config import NotificationSettings
from libanaf.exceptions import ConfigurationError, TokenExpiredError
from libanaf.failure_tracker import record_success, record_sync_failure
from libanaf.invoices.download import SyncOutcome
from libanaf.invoices.process import ProcessOutcome

logger = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_CONFIGURATION = 2


def report_sync(result: SyncOutcome | Exception, settings: NotificationSettings, state_file: Path) -> int:
    """Record a download run in the Sync failure counter, send any alert and choose the exit code.

    - Every Message downloaded or already present: reset the counter, exit 0.
    - Some Messages failed: count a Sync failure but exit 0, the next run usually gets the missing ZIPs.
    - Token expired: alert at once, counter untouched, exit 1.
    - Configuration error: alert at once, counter untouched, exit 2.
    - Any other exception (network, ANAF, unexpected): count a Sync failure, exit 1.

    A counted failure alerts once per streak, on the first run at or past the threshold.

    Args:
        result: The run's ``SyncOutcome``, or the exception that ended it.
        settings: Notification settings; ``email_to`` unset disables the counter and alerts.
        state_file: JSON file holding the Sync failure counter.

    Returns:
        int: The process exit code.
    """
    tracking = bool(settings.email_to)

    fatal = _alert_now(result, settings)
    if fatal is not None:
        return fatal

    if isinstance(result, SyncOutcome) and not result.failed:
        if tracking:
            record_success(state_file)
        return EXIT_OK

    if isinstance(result, SyncOutcome):
        details = "\n".join(f"{message_id}: {reason}" for message_id, reason in result.failed.items())
        logger.warning(f"{len(result.failed)} Message(s) failed to download:\n{details}")
        exit_code = EXIT_OK
    else:
        details = f"{type(result).__name__}: {result}"
        logger.error(f"Sync failed: {details}", exc_info=result)
        exit_code = EXIT_FAILURE

    if tracking:
        count, alert_due = record_sync_failure(state_file, settings.sync_failure_threshold)
        if alert_due:
            notifications.send_sync_failure_alert(settings, count, details)
    return exit_code


def report_process(result: ProcessOutcome | Exception, settings: NotificationSettings) -> int:
    """Send any alert for a process run and choose the exit code; the Sync failure counter is not touched.

    - Every XML converted or already converted: exit 0.
    - Some ZIPs or XMLs failed: exit 1, so systemd marks the unit failed; the next run retries them.
    - Token expired: alert at once, exit 1.
    - Configuration error: alert at once, exit 2.
    - Any other exception: exit 1.

    Args:
        result: The run's ``ProcessOutcome``, or the exception that ended it.
        settings: Notification settings; ``email_to`` unset disables the alerts.

    Returns:
        int: The process exit code.
    """
    fatal = _alert_now(result, settings)
    if fatal is not None:
        return fatal
    if isinstance(result, ProcessOutcome):
        if not result.failed:
            return EXIT_OK
        details = "\n".join(f"{path}: {reason}" for path, reason in result.failed.items())
        logger.warning(f"{len(result.failed)} file(s) failed to process:\n{details}")
        return EXIT_FAILURE
    logger.error(f"Process failed: {type(result).__name__}: {result}", exc_info=result)
    return EXIT_FAILURE


def _alert_now(result: object, settings: NotificationSettings) -> int | None:
    """Alert at once on an expired token or a configuration error and return its exit code; None otherwise."""
    if isinstance(result, TokenExpiredError):
        logger.error(f"ANAF token expired — hard re-auth required: {result}")
        if settings.email_to:
            notifications.send_token_expired_alert(settings, str(result))
        return EXIT_FAILURE
    if isinstance(result, ConfigurationError):
        logger.error(f"Configuration error: {result}")
        if settings.email_to:
            notifications.send_configuration_error_alert(settings, str(result))
        return EXIT_CONFIGURATION
    return None
