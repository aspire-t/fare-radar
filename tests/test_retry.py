import pytest

from fare_radar.config import Blogger
from fare_radar.models import Note
from fare_radar.source import LoginExpiredError
from fare_radar.watcher import fetch_with_retry

B = Blogger("h", "6123689e000000000100930d", "博主A", "tok")


def test_succeeds_after_two_failures():
    class Src:
        def __init__(self):
            self.calls = 0

        def list_notes(self, b):
            self.calls += 1
            if self.calls < 3:
                raise RuntimeError("timeout")
            return [Note("n1", b.user_id, "标题", "t")]

    slept = []
    src = Src()
    notes = fetch_with_retry(src, B, sleep=slept.append)
    assert len(notes) == 1
    assert src.calls == 3
    assert len(slept) == 2


def test_gives_up_after_retries():
    class Src:
        def __init__(self):
            self.calls = 0

        def list_notes(self, b):
            self.calls += 1
            raise RuntimeError("timeout")

    src = Src()
    with pytest.raises(RuntimeError):
        fetch_with_retry(src, B, sleep=lambda _: None)
    assert src.calls == 3


def test_login_error_is_not_retried():
    class Src:
        def __init__(self):
            self.calls = 0

        def list_notes(self, b):
            self.calls += 1
            raise LoginExpiredError("not logged in")

    src = Src()
    with pytest.raises(LoginExpiredError):
        fetch_with_retry(src, B, sleep=lambda _: None)
    assert src.calls == 1


def test_no_retry_when_first_call_succeeds():
    class Src:
        def __init__(self):
            self.calls = 0

        def list_notes(self, b):
            self.calls += 1
            return [Note("n1", b.user_id, "标题", "t")]

    slept = []
    src = Src()
    fetch_with_retry(src, B, sleep=slept.append)
    assert src.calls == 1
    assert slept == []
