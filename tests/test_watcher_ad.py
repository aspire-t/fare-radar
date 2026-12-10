import sqlite3

import httpx
import pytest

from fare_radar.config import Blogger, Settings
from fare_radar.models import Note
from fare_radar.watcher import run_once


def note(nid, title, context=""):
    return Note(nid, "4304988717" + "0" * 12, title, "tok", context)


class AdsClient:
    def __init__(self, answer):
        self.answer, self.calls = answer, 0

    def post(self, url, **kwargs):
        self.calls += 1
        return httpx.Response(200, json={
            "choices": [{"message": {"content": self.answer}}]})


def settings(endpoint):
    return Settings(
        bloggers=[Blogger("X", "4304988717" + "0" * 12, "博主A", "tok")],
        interval_seconds=1800, webhook_platform="wecom", webhook_url="https://h",
        webhook_secret=None, db_path=None,
        llm_endpoint=endpoint, llm_model="cn:glm-5.3-flash", llm_api_key="sk-test",
    )


class Source:
    def __init__(self, notes, detail="下载携程App立减100"):
        self.notes, self.detail, self.detail_calls = notes, detail, 0

    def check_login(self):
        return True

    def list_notes(self, blogger):
        return list(self.notes)

    def refresh_token(self, blogger):
        return None

    def get_note_detail(self, note):
        self.detail_calls += 1
        return self.detail


@pytest.fixture
def store(tmp_path):
    from fare_radar.store import Store
    s = Store(tmp_path / "state.sqlite3")
    s.initialize()
    s.mark_blogger_seen("4304988717" + "0" * 12, [])
    return s


def notifier():
    class N:
        def __init__(self):
            self.messages = []

        def send(self, title, lines):
            self.messages.append((title, lines))

        def send_notes(self, title, cards, names):
            self.messages.append((title, cards))

    return N()


def test_ad_note_is_not_pushed(store):
    src = Source([note("609a42f4000000000100956b", "五一机票 上海往返日本")])
    n = notifier()
    result = run_once(settings("http://llm/v1"), src, store, n,
                      sleep=lambda _: None, llm_client=AdsClient("YES"))
    assert result.new_count == 0
    assert n.messages == []


def test_non_ad_note_is_pushed(store):
    src = Source([note("609a42f4000000000100956b", "五一机票 上海往返日本")])
    n = notifier()
    result = run_once(settings("http://llm/v1"), src, store, n,
                      sleep=lambda _: None, llm_client=AdsClient("NO"))
    assert result.new_count == 1
    assert n.messages


def test_disabled_llm_does_not_call(store):
    src = Source([note("609a42f4000000000100956b", "五一机票 上海往返日本")])
    client = AdsClient("YES")
    run_once(settings(""), src, store, notifier(),
             sleep=lambda _: None, llm_client=client)
    assert client.calls == 0


def test_empty_context_is_fetched_and_saved(store):
    src = Source([note("609a42f4000000000100956b", "五一机票 上海往返日本")],
                 detail="下载携程App立减100 #机票 #旅行 #优惠")
    run_once(settings("http://llm/v1"), src, store, notifier(),
             sleep=lambda _: None, llm_client=AdsClient("NO"))
    assert src.detail_calls == 1
    with sqlite3.connect(store.db_path) as c:
        saved = c.execute("SELECT context FROM notes WHERE note_id=?",
                          ("609a42f4000000000100956b",)).fetchone()[0]
    assert "下载携程App立减100" in saved
    assert "#机票" not in saved


def test_all_hashtags_removed(store):
    src = Source([note("609a42f4000000000100956b", "五一机票 上海往返日本")],
                 detail="下载携程App立减100 #机票 #旅行 #优惠")
    run_once(settings("http://llm/v1"), src, store, notifier(),
             sleep=lambda _: None, llm_client=AdsClient("NO"))
    with sqlite3.connect(store.db_path) as c:
        saved = c.execute("SELECT context FROM notes WHERE note_id=?",
                          ("609a42f4000000000100956b",)).fetchone()[0]
    assert saved == "下载携程App立减100   "


def test_client_is_reused(store, monkeypatch):
    import httpx as httpx_module
    from fare_radar import watcher

    instances = []

    class CountingClient:
        def __init__(self):
            instances.append(self)

        def post(self, url, **kwargs):
            return httpx_module.Response(200, json={
                "choices": [{"message": {"content": "NO"}}]})

        def close(self):
            pass

    monkeypatch.setattr(watcher.httpx, "Client", CountingClient)
    src = Source([
        note("609a42f4000000000100956b", "五一机票 上海往返日本"),
        note("60a000000000000001000000", "国庆上海往返日本"),
    ])
    run_once(settings("http://llm/v1"), src, store, notifier(),
             sleep=lambda _: None)
    assert len(instances) == 1


def test_non_string_detail_does_not_break_round(store):
    class WeirdSource(Source):
        def get_note_detail(self, note):
            return {"desc": "下载携程App"}

    src = WeirdSource([note("609a42f4000000000100956b", "五一机票 上海往返日本")])
    n = notifier()
    result = run_once(settings("http://llm/v1"), src, store, n,
                      sleep=lambda _: None, llm_client=AdsClient("NO"))
    assert result.new_count == 1
    assert n.messages


def test_detail_failure_pushes(store):
    class BrokenSource(Source):
        def get_note_detail(self, note):
            raise RuntimeError("detail down")

    src = BrokenSource([note("609a42f4000000000100956b", "五一机票 上海往返日本")])
    n = notifier()
    result = run_once(settings("http://llm/v1"), src, store, n,
                      sleep=lambda _: None, llm_client=AdsClient("YES"))
    assert result.new_count == 1
    assert n.messages
