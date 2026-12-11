"""Tests for the Sync failure reporter: counter, alerts and exit code."""

from pathlib import Path

import pytest

from libanaf.config import NotificationSettings
from libanaf.exceptions import AnafRequestError, ConfigurationError, TokenExpiredError
from libanaf.failure_tracker import SyncState, _load
from libanaf.invoices.download import SyncOutcome
from libanaf.invoices.process import ProcessOutcome
from libanaf.sync_report import report_process, report_sync

OK = SyncOutcome(listed=2, already_present=1, downloaded=[Path("a.zip")])
PARTIAL = SyncOutcome(listed=2, already_present=0, downloaded=[Path("a.zip")], failed={"42": "HTTP 500"})


@pytest.fixture
def alerts(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Record (subject, body) of every email the reporter sends."""
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "libanaf.notifications.send_email",
        lambda subject, body, settings: sent.append((subject, body)),
    )
    return sent


def _settings(threshold: int = 2) -> NotificationSettings:
    return NotificationSettings(email_to="ops@example.com", sync_failure_threshold=threshold)


def test_success_exits_0_and_resets_counter(tmp_path: Path, alerts: list) -> None:
    state = tmp_path / "state.json"
    report_sync(AnafRequestError("down"), _settings(), state)

    assert report_sync(OK, _settings(), state) == 0
    assert _load(state) == SyncState()


def test_partial_failure_exits_0_but_counts_as_sync_failure(tmp_path: Path, alerts: list) -> None:
    state = tmp_path / "state.json"

    assert report_sync(PARTIAL, _settings(), state) == 0
    assert _load(state).sync_failures == 1


def test_one_alert_at_threshold_with_real_count_and_failed_ids(tmp_path: Path, alerts: list) -> None:
    state = tmp_path / "state.json"

    for _ in range(4):
        report_sync(PARTIAL, _settings(threshold=2), state)

    assert len(alerts) == 1
    subject, body = alerts[0]
    assert "2 consecutive" in subject
    assert "42: HTTP 500" in body


def test_whole_run_failure_exits_1_and_alert_carries_exception(tmp_path: Path, alerts: list) -> None:
    state = tmp_path / "state.json"

    assert report_sync(AnafRequestError("ANAF down"), _settings(threshold=1), state) == 1
    assert "ANAF down" in alerts[0][1]


def test_token_expired_alerts_immediately_without_counter(tmp_path: Path, alerts: list) -> None:
    state = tmp_path / "state.json"

    assert report_sync(TokenExpiredError("dead"), _settings(), state) == 1
    assert len(alerts) == 1
    assert "token expired" in alerts[0][0]
    assert _load(state).sync_failures == 0


def test_configuration_error_exits_2_alerts_immediately_without_counter(tmp_path: Path, alerts: list) -> None:
    state = tmp_path / "state.json"

    assert report_sync(ConfigurationError("no CIF"), _settings(), state) == 2
    assert len(alerts) == 1
    assert "no CIF" in alerts[0][1]
    assert _load(state).sync_failures == 0


def test_without_email_to_no_state_and_no_alerts(tmp_path: Path, alerts: list) -> None:
    state = tmp_path / "state.json"

    assert report_sync(AnafRequestError("down"), NotificationSettings(), state) == 1
    assert report_sync(PARTIAL, NotificationSettings(), state) == 0
    assert not state.exists()
    assert alerts == []


def test_state_file_written_before_the_rename_still_counts(tmp_path: Path, alerts: list) -> None:
    state = tmp_path / "state.json"
    state.write_text('{"network_failures": 1}')

    report_sync(PARTIAL, _settings(threshold=2), state)

    assert _load(state).sync_failures == 2
    assert len(alerts) == 1


def test_old_threshold_env_name_still_works(monkeypatch: pytest.MonkeyPatch) -> None:
    from libanaf.config import AuthSettings, Settings

    monkeypatch.setenv("LIBANAF_NOTIFICATION__NETWORK_FAILURE_THRESHOLD", "7")
    settings = Settings(auth=AuthSettings(client_id="c", client_secret="s", redirect_uri="https://r.example"))

    assert settings.notification.sync_failure_threshold == 7


def test_counter_already_past_threshold_alerts_once(tmp_path: Path, alerts: list) -> None:
    state = tmp_path / "state.json"
    state.write_text('{"network_failures": 7}')

    for _ in range(3):
        report_sync(PARTIAL, _settings(threshold=5), state)

    assert len(alerts) == 1
    assert "8 consecutive" in alerts[0][0]


def test_success_rearms_the_alert(tmp_path: Path, alerts: list) -> None:
    state = tmp_path / "state.json"

    report_sync(PARTIAL, _settings(threshold=1), state)
    report_sync(OK, _settings(threshold=1), state)
    report_sync(PARTIAL, _settings(threshold=1), state)

    assert len(alerts) == 2


@pytest.mark.parametrize(
    ("result", "exit_code", "alert_count"),
    [
        (ProcessOutcome(converted=[Path("a.pdf")], already_converted=3), 0, 0),
        (ProcessOutcome(failed={Path("a.xml"): "HTTP 500"}), 1, 0),
        (AnafRequestError("down"), 1, 0),
        (TokenExpiredError("dead"), 1, 1),
        (ConfigurationError("no CIF"), 2, 1),
    ],
)
def test_report_process_exit_codes_and_alerts(
    tmp_path: Path, alerts: list, result: ProcessOutcome | Exception, exit_code: int, alert_count: int
) -> None:
    state = tmp_path / "state.json"

    assert report_process(result, _settings()) == exit_code
    assert len(alerts) == alert_count
    assert not state.exists()
