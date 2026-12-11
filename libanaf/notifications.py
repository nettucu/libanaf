"""Email notifications for sync failures.

Uses the stdlib ``smtplib`` so no additional dependencies are required.
Errors during sending are logged but never propagate — a notification
failure must not mask the original sync failure.
"""

from __future__ import annotations

import logging
import smtplib
from datetime import datetime
from email.message import EmailMessage

from libanaf.config import NotificationSettings

logger = logging.getLogger(__name__)

_FROM_ADDR = "libanaf@localhost"


def send_email(subject: str, body: str, settings: NotificationSettings) -> None:
    """Send a plain-text notification email to ``settings.email_to`` via SMTP.

    When ``smtp_user`` and ``smtp_password`` are both set the connection is
    upgraded with STARTTLS before authentication (required for Gmail on port 587).
    Without credentials the message is sent over a plain unauthenticated
    connection, suitable for a local relay on port 25. Does nothing when
    ``email_to`` is unset.

    Args:
        subject: Email subject line.
        body: Plain-text email body.
        settings: Recipient and SMTP connection settings.
    """
    if not settings.email_to:
        return
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.smtp_user if settings.smtp_user else _FROM_ADDR
    msg["To"] = settings.email_to
    msg.set_content(body)

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            if settings.smtp_user and settings.smtp_password:
                smtp.starttls()
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
        logger.info(f"Notification sent to {settings.email_to}: {subject!r}")
    except Exception as exc:
        logger.error(f"Failed to send notification email to {settings.email_to}: {exc}")


def _now() -> str:
    """Return the current local time as an ISO 8601 string, to the second."""
    return datetime.now().isoformat(timespec="seconds")


def send_token_expired_alert(settings: NotificationSettings, error: str) -> None:
    """Send an alert that the ANAF refresh token has expired.

    Args:
        settings: Recipient and SMTP connection settings.
        error: String representation of the underlying OAuth2 error.
    """
    body = (
        f"LibANAF sync failed at {_now()} because the ANAF\n"
        "OAuth2 refresh token is no longer valid. A hard re-authorization is required.\n\n"
        f"Underlying error: {error}\n\n"
        "To fix this, run:\n\n"
        "    libanaf auth\n\n"
        "and follow the browser-based login flow.\n"
    )
    send_email("[libanaf] ANAF token expired — manual re-auth required", body, settings)


def send_configuration_error_alert(settings: NotificationSettings, error: str) -> None:
    """Send an alert that the sync cannot run because of a configuration error.

    Args:
        settings: Recipient and SMTP connection settings.
        error: Description of the configuration problem.
    """
    body = (
        f"LibANAF sync failed at {_now()} because of a configuration error.\n\n"
        f"Error: {error}\n\n"
        "Fix the setting (see secrets/.env.example); every run fails until then.\n"
    )
    send_email("[libanaf] sync configuration error", body, settings)


def send_sync_failure_alert(settings: NotificationSettings, failure_count: int, details: str) -> None:
    """Send an alert that consecutive Sync failures have reached the configured threshold.

    Args:
        settings: Recipient and SMTP connection settings.
        failure_count: Current consecutive failure count.
        details: The last run's failure: failed Message IDs with reasons, or the exception.
    """
    body = (
        f"LibANAF sync has failed {failure_count} consecutive time(s) as of {_now()}.\n\n"
        f"Last run:\n{details}\n\n"
        "Usually a network outage or ANAF API unavailability; failed Messages are\n"
        "retried on the next run. No action is needed if ANAF is temporarily down; the next successful\n"
        "sync will automatically reset the failure counter.\n"
    )
    send_email(f"[libanaf] {failure_count} consecutive sync failure(s)", body, settings)
