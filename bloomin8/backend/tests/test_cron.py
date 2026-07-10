"""6-field (with seconds) cron parser + day-of-week convention conversion."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.scheduler import _convert_dow, local_tz, now_local, parse_cron


def test_six_field_parses_seconds():
    trig = parse_cron("0 */30 * * * *")
    fields = {f.name: str(f) for f in trig.fields}
    assert fields["second"] == "0"
    assert fields["minute"] == "*/30"


def test_five_field_defaults_seconds_to_zero():
    trig = parse_cron("*/30 * * * *")
    fields = {f.name: str(f) for f in trig.fields}
    assert fields["second"] == "0"
    assert fields["minute"] == "*/30"


def test_invalid_field_count_raises():
    with pytest.raises(ValueError):
        parse_cron("* * *")


def test_dow_conversion_standard_cron_to_apscheduler():
    # Standard cron: 0 and 7 are both Sunday.
    assert _convert_dow("0") == "sun"
    assert _convert_dow("7") == "sun"
    assert _convert_dow("1") == "mon"
    assert _convert_dow("5") == "fri"
    # Lists and ranges convert element-wise.
    assert _convert_dow("1-5") == "mon-fri"
    assert _convert_dow("0,6") == "sun,sat"
    # Names / wildcard pass through.
    assert _convert_dow("*") == "*"
    assert _convert_dow("mon") == "mon"


def test_dow_sunday_is_parseable_both_ways():
    # Both `0` and `7` must build a valid trigger firing on Sunday.
    for expr in ("0 0 12 * * 0", "0 0 12 * * 7"):
        trig = parse_cron(expr)
        fields = {f.name: str(f) for f in trig.fields}
        assert "sun" in fields["day_of_week"]


def test_tz_env_drives_both_trigger_and_history_timestamp(monkeypatch):
    """With TZ=Asia/Taipei, the cron trigger evaluates in Taipei time and the
    history clock stamps Taipei wall-clock time (not the container's UTC)."""
    monkeypatch.setenv("TZ", "Asia/Taipei")
    taipei = ZoneInfo("Asia/Taipei")

    # 1) The shared timezone source resolves to Taipei.
    assert local_tz() == taipei

    # 2) The cron trigger carries Taipei tz, so "every day at 08:00" next fires
    #    at Taipei 08:00 (UTC 00:00) - never at the container's UTC 08:00.
    trig = parse_cron("0 0 8 * * *")
    assert trig.timezone == taipei
    # Ask for the next fire after Taipei 07:00 today; it must be Taipei 08:00.
    now = datetime(2026, 7, 7, 7, 0, tzinfo=taipei)
    nxt = trig.get_next_fire_time(None, now)
    assert nxt.hour == 8 and nxt.tzinfo == taipei
    assert nxt.utcoffset().total_seconds() == 8 * 3600

    # 3) History timestamps are naive Taipei wall-clock, matching the trigger.
    stamp = now_local()
    assert stamp.tzinfo is None  # naive local ISO, as stored in history
    expected = datetime.now(taipei)
    # Same wall-clock minute as "now in Taipei" (allow a small execution skew).
    assert abs((stamp - expected.replace(tzinfo=None)).total_seconds()) < 5


def test_no_tz_env_falls_back_to_system_local(monkeypatch):
    """An unset TZ falls back to the process/system local zone rather than
    raising - the cron trigger and history clock still get a concrete zone."""
    monkeypatch.delenv("TZ", raising=False)
    assert local_tz() is not None
    assert now_local().tzinfo is None
