import datetime
from zoneinfo import ZoneInfo

from fare_radar.config import Blogger, Settings
from fare_radar.cli import quiet_wait

TZ = ZoneInfo("Asia/Shanghai")


def _settings(**kw):
    base = dict(
        bloggers=[Blogger("h", "6123689e000000000100930d", "A", "t")],
        interval_seconds=1800,
        webhook_platform="feishu",
        webhook_url="",
        webhook_secret=None,
        db_path=None,
        quiet_start=1,
        quiet_end=8,
        timezone="Asia/Shanghai",
    )
    base.update(kw)
    return Settings(**base)


def test_quiet_wait_sleeps_during_night():
    slept = []
    now = lambda: datetime.datetime(2026, 12, 3, 3, 0, tzinfo=TZ)
    skipped = quiet_wait(_settings(), sleep=slept.append, now_fn=now)
    assert skipped is True
    assert slept == [5 * 3600]


def test_quiet_wait_noop_during_day():
    slept = []
    now = lambda: datetime.datetime(2026, 12, 3, 12, 0, tzinfo=TZ)
    skipped = quiet_wait(_settings(), sleep=slept.append, now_fn=now)
    assert skipped is False
    assert slept == []


def test_quiet_wait_disabled_when_zero():
    slept = []
    now = lambda: datetime.datetime(2026, 12, 3, 3, 0, tzinfo=TZ)
    skipped = quiet_wait(_settings(quiet_start=0, quiet_end=0), sleep=slept.append, now_fn=now)
    assert skipped is False
