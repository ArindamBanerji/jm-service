"""Tests for the timing safety module."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil
import subprocess

from jm_hosted.timing import is_after, is_not_future, server_now


def test_is_not_future_now() -> None:
    """Current time is not future."""
    assert is_not_future(datetime.now(timezone.utc))


def test_is_not_future_past() -> None:
    """Past time is not future."""
    assert is_not_future(datetime.now(timezone.utc) - timedelta(hours=48))


def test_is_not_future_slight_ahead() -> None:
    """262ms ahead (the actual Railway skew) is not future."""
    assert is_not_future(datetime.now(timezone.utc) + timedelta(milliseconds=262))


def test_is_not_future_1h_ahead() -> None:
    """1 hour ahead is not future (within 24h tolerance)."""
    assert is_not_future(datetime.now(timezone.utc) + timedelta(hours=1))


def test_is_not_future_25h_ahead() -> None:
    """25 hours ahead is future (exceeds 24h tolerance)."""
    assert not is_not_future(datetime.now(timezone.utc) + timedelta(hours=25))


def test_is_not_future_custom_tolerance() -> None:
    """Custom tolerance works."""
    ts = datetime.now(timezone.utc) + timedelta(hours=2)
    assert not is_not_future(ts, tolerance_hours=1)
    assert is_not_future(ts, tolerance_hours=3)


def test_is_not_future_24h_boundary() -> None:
    """The exact configured boundary is accepted."""
    assert is_not_future(server_now() + timedelta(hours=24))


def test_is_after_basic() -> None:
    """Temporal ordering check."""
    t1 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    t2 = datetime(2026, 1, 2, tzinfo=timezone.utc)
    assert is_after(t2, t1)
    assert not is_after(t1, t2)


def test_is_after_equal() -> None:
    """Equal timestamps: later >= earlier is true."""
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert is_after(t, t)


def test_server_now_is_aware() -> None:
    """server_now returns timezone-aware UTC."""
    now = server_now()
    assert now.tzinfo is not None
    assert now.tzinfo == timezone.utc


def test_server_now_is_recent() -> None:
    """server_now is within 1 second of datetime.now(utc)."""
    before = datetime.now(timezone.utc)
    now = server_now()
    after = datetime.now(timezone.utc)
    assert before <= now <= after


def test_skew_scenario_railway() -> None:
    """A client clock 262ms ahead remains within the safe future window."""
    server_time = datetime.now(timezone.utc)
    client_time = server_time + timedelta(milliseconds=262)
    old_check = client_time <= server_time
    assert not old_check, "Old check would have rejected this"
    assert is_not_future(client_time), "New check correctly accepts 262ms skew"


def test_skew_scenario_extreme() -> None:
    """Even 10 seconds of skew is fine."""
    client_time = datetime.now(timezone.utc) + timedelta(seconds=10)
    assert is_not_future(client_time)


def test_no_direct_now_comparisons() -> None:
    """The production grep check rejects direct now comparisons."""
    repo = Path(__file__).resolve().parents[2]
    bash = shutil.which("bash")
    if bash is None or "WindowsApps" in bash:
        bash = r"C:\Program Files\Git\bin\bash.exe"
    result = subprocess.run(
        [bash, "scripts/check_timing.sh"],
        capture_output=True,
        text=True,
        cwd=repo,
        check=False,
    )
    assert result.returncode == 0, f"Timing violations found:\n{result.stdout}\n{result.stderr}"
