import datetime

from zoneinfo import ZoneInfo

from fare_radar.watcher import in_quiet_window, seconds_until_active

TZ = ZoneInfo("Asia/Shanghai")


def at(hour, minute=0):
    return datetime.datetime(2026, 12, 3, hour, minute, tzinfo=TZ)


def test_quiet_window_covers_midnight_to_eight():
    assert in_quiet_window(at(1, 0), 1, 8)
    assert in_quiet_window(at(3, 30), 1, 8)
    assert in_quiet_window(at(7, 59), 1, 8)


def test_outside_quiet_window():
    assert not in_quiet_window(at(0, 59), 1, 8)
    assert not in_quiet_window(at(8, 0), 1, 8)
    assert not in_quiet_window(at(12, 0), 1, 8)
    assert not in_quiet_window(at(23, 59), 1, 8)


def test_disabled_when_start_equals_end():
    assert not in_quiet_window(at(3, 0), 0, 0)


def test_wrapped_window_across_midnight():
    # 23:00-06:00 这种跨零点的窗口
    assert in_quiet_window(at(23, 30), 23, 6)
    assert in_quiet_window(at(2, 0), 23, 6)
    assert not in_quiet_window(at(12, 0), 23, 6)


def test_seconds_until_active():
    assert seconds_until_active(at(7, 0), 1, 8) == 3600
    assert seconds_until_active(at(1, 0), 1, 8) == 7 * 3600
