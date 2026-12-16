import httpx
import pytest

from fare_radar.ad_filter import is_ad
from fare_radar.config import Blogger, Settings
from fare_radar.models import Note


@pytest.fixture
def settings():
    return Settings(
        bloggers=[Blogger("h", "4304988717" + "0" * 12, "n", "tok")],
        interval_seconds=1800, webhook_platform="wecom", webhook_url="https://h",
        webhook_secret=None, db_path=None,
        llm_endpoint="http://llm/v1", llm_model="cn:glm-5.3-flash", llm_api_key="sk-test",
    )


@pytest.fixture
def note():
    return Note("609a42f4000000000100956b", "4304988717" + "0" * 12,
                "五一机票", "tok", "下载携程App立减100")


class FakeClient:
    def __init__(self, response=None, exc=None):
        self.response, self.exc, self.calls = response, exc, []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.exc:
            raise self.exc
        return self.response


def response_with(content):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def test_yes_returns_true(note, settings):
    client = FakeClient(response_with("YES"))
    assert is_ad(note, settings, client) is True


def test_no_returns_false(note, settings):
    client = FakeClient(response_with("NO"))
    assert is_ad(note, settings, client) is False


def test_lowercase_yes_returns_true(note, settings):
    client = FakeClient(response_with(" yes \n"))
    assert is_ad(note, settings, client) is True


def test_verbose_answer_does_not_filter(note, settings):
    client = FakeClient(response_with("YES. 这条是广告"))
    assert is_ad(note, settings, client) is False


def test_api_error_does_not_filter(note, settings):
    client = FakeClient(exc=httpx.TimeoutException("timeout"))
    assert is_ad(note, settings, client) is False


def test_empty_context_still_calls_llm(note, settings):
    client = FakeClient(response_with("NO"))
    blank = Note(note.note_id, note.blogger_user_id, note.title, note.xsec_token, "")
    assert is_ad(blank, settings, client) is False
    assert len(client.calls) == 1


def test_request_shape(note, settings):
    client = FakeClient(response_with("NO"))
    is_ad(note, settings, client)
    url, kwargs = client.calls[0]
    assert url == "http://llm/v1/chat/completions"
    assert kwargs["headers"]["Authorization"] == "Bearer sk-test"
    assert kwargs["json"]["model"] == "cn:glm-5.3-flash"
    assert kwargs["json"]["max_tokens"] == 20
    assert kwargs["timeout"] == 5.0
    system = kwargs["json"]["messages"][0]["content"]
    user = kwargs["json"]["messages"][1]["content"]
    assert "只回答 YES 或 NO" in system
    assert "标题：五一机票" in user
    assert "下载携程App立减100" in user


def test_no_api_key_sends_no_auth_header(note, settings):
    from dataclasses import replace
    no_key = replace(settings, llm_api_key=None)
    client = FakeClient(response_with("NO"))
    is_ad(note, no_key, client)
    assert "Authorization" not in client.calls[0][1]["headers"]


def test_yes_logs_ad_verdict(note, settings, caplog):
    import logging
    with caplog.at_level(logging.INFO, logger="fare_radar.ad_filter"):
        is_ad(note, settings, FakeClient(response_with("YES")))
    assert any("ad check" in r.message and "YES" in r.message for r in caplog.records)


def test_no_logs_normal_verdict(note, settings, caplog):
    import logging
    with caplog.at_level(logging.INFO, logger="fare_radar.ad_filter"):
        is_ad(note, settings, FakeClient(response_with("NO")))
    assert any("ad check" in r.message and "NO" in r.message for r in caplog.records)


def test_failure_logs_error(note, settings, caplog):
    import logging
    with caplog.at_level(logging.WARNING, logger="fare_radar.ad_filter"):
        is_ad(note, settings, FakeClient(exc=httpx.TimeoutException("timeout")))
    assert any("ad check" in r.message and "failed" in r.message for r in caplog.records)


class RecordingStore:
    def __init__(self):
        self.calls = []

    def record_llm_call(self, note, verdict):
        self.calls.append((note.note_id, verdict))


def test_is_ad_records_yes(note, settings):
    store = RecordingStore()
    assert is_ad(note, settings, FakeClient(response_with("YES")), store) is True
    assert store.calls == [(note.note_id, "YES")]


def test_is_ad_records_no(note, settings):
    store = RecordingStore()
    assert is_ad(note, settings, FakeClient(response_with("NO")), store) is False
    assert store.calls == [(note.note_id, "NO")]


def test_is_ad_records_error(note, settings):
    store = RecordingStore()
    assert is_ad(note, settings, FakeClient(exc=httpx.TimeoutException("t")), store) is False
    assert store.calls == [(note.note_id, "ERROR:timeout")]


def test_store_failure_does_not_affect_verdict(note, settings):
    class Broken:
        def record_llm_call(self, note, verdict):
            raise RuntimeError("db down")

    assert is_ad(note, settings, FakeClient(response_with("YES")), Broken()) is True


def test_no_store_skips_recording(note, settings):
    assert is_ad(note, settings, FakeClient(response_with("YES"))) is True


def test_cached_verdict_skips_llm(note, settings):
    class Cached:
        def cached_llm_verdict(self, note_id):
            return "YES"

        def record_llm_call(self, note, verdict):
            raise AssertionError("should not record again")

    client = FakeClient(response_with("NO"))  # 若真调用会返回 NO
    assert is_ad(note, settings, client, Cached()) is True
    assert client.calls == []


def test_error_verdict_calls_llm_again(note, settings):
    class Cached:
        def cached_llm_verdict(self, note_id):
            return None

        def record_llm_call(self, note, verdict):
            pass

    client = FakeClient(response_with("YES"))
    assert is_ad(note, settings, client, Cached()) is True
    assert len(client.calls) == 1


def test_error_category_parse(note, settings):
    class Store:
        def cached_llm_verdict(self, nid): return None
        def record_llm_call(self, n, verdict): self.verdict = verdict
    s = Store()
    class BadJson:
        def post(self, *a, **k):
            r = httpx.Response(200, text="not json")
            return r
    is_ad(note, settings, BadJson(), s)
    assert s.verdict == "ERROR:parse"


def test_error_category_other_is_not_cached(note, settings, tmp_path):
    from fare_radar.store import Store as RealStore
    s = RealStore(tmp_path / "t.db")
    s.initialize()
    s.record_llm_call(note, "ERROR:timeout")
    assert s.cached_llm_verdict(note.note_id) is None
