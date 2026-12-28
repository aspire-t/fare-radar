import asyncio
from unittest.mock import patch

from fare_radar.source import make_mcp_caller


class _FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    async def initialize(self):
        pass

    async def call_tool(self, name, arguments):
        from fare_radar.source import _tool_result_to_python
        class Result:
            isError = False
            is_error = False
            structuredContent = {"ok": True}
            content = []
        return _tool_result_to_python(Result())


class _Ctx:
    def __init__(self, counter):
        self.counter = counter

    async def __aenter__(self):
        self.counter["opened"] += 1
        read = object()
        write = object()
        return (read, write)

    async def __aexit__(self, *a):
        self.counter["closed"] += 1


def test_caller_reuses_mcp_connection():
    counter = {"opened": 0, "closed": 0}

    def fake_client(endpoint):
        return _Ctx(counter)

    with patch("fare_radar.source.streamable_http_client", fake_client), \
         patch("fare_radar.source.ClientSession", lambda r, w: _FakeSession()):
        caller = make_mcp_caller("http://fake/mcp")
        caller.call("t1", {})
        caller.call("t2", {})
    assert counter["opened"] == 1, counter


def test_caller_rebuilds_session_after_failure():
    counter = {"opened": 0, "closed": 0}

    def fake_client(endpoint):
        return _Ctx(counter)

    class FlakySession(_FakeSession):
        calls = 0

        async def call_tool(self, name, arguments):
            FlakySession.calls += 1
            if FlakySession.calls == 1:
                raise RuntimeError("connection lost")
            return await super().call_tool(name, arguments)

    with patch("fare_radar.source.streamable_http_client", fake_client), \
         patch("fare_radar.source.ClientSession", lambda r, w: FlakySession()):
        caller = make_mcp_caller("http://fake/mcp")
        try:
            caller.call("t1", {})
        except RuntimeError:
            pass
        caller.call("t2", {})
    assert counter["opened"] == 2, counter
    assert counter["closed"] >= 1, counter


def test_failed_session_context_closed():
    counter = {"opened": 0, "closed": 0}

    def fake_client(endpoint):
        return _Ctx(counter)

    class FailingInit(_FakeSession):
        async def initialize(self):
            raise RuntimeError("init failed")

    with patch("fare_radar.source.streamable_http_client", fake_client), \
         patch("fare_radar.source.ClientSession", lambda r, w: FailingInit()):
        caller = make_mcp_caller("http://fake/mcp")
        try:
            caller.call("t1", {})
        except RuntimeError:
            pass
    assert counter["opened"] == counter["closed"], counter


def test_contexts_exit_in_the_task_they_were_entered_in():
    tasks = {}

    class TaskCtx:
        async def __aenter__(self):
            tasks["streams_enter"] = asyncio.current_task()
            return (object(), object())

        async def __aexit__(self, *a):
            tasks["streams_exit"] = asyncio.current_task()

    class TaskSession(_FakeSession):
        async def __aenter__(self):
            tasks["session_enter"] = asyncio.current_task()
            return self

        async def __aexit__(self, *a):
            tasks["session_exit"] = asyncio.current_task()

        async def call_tool(self, name, arguments):
            raise RuntimeError("connection lost")

    with patch("fare_radar.source.streamable_http_client", lambda _e: TaskCtx()), \
         patch("fare_radar.source.ClientSession", lambda r, w: TaskSession()):
        caller = make_mcp_caller("http://fake/mcp")
        try:
            caller.call("t1", {})
        except RuntimeError:
            pass
    assert tasks["streams_exit"] is tasks["streams_enter"], tasks
    assert tasks["session_exit"] is tasks["session_enter"], tasks


def test_business_error_does_not_rebuild_session():
    counter = {"opened": 0, "closed": 0}

    def fake_client(endpoint):
        return _Ctx(counter)

    class BusinessErrorSession(_FakeSession):
        async def call_tool(self, name, arguments):
            class Result:
                isError = True
                is_error = True
                content = [type("B", (), {"text": "xsec_token expired"})()]
                structuredContent = None
            return Result()

    with patch("fare_radar.source.streamable_http_client", fake_client), \
         patch("fare_radar.source.ClientSession", lambda r, w: BusinessErrorSession()):
        caller = make_mcp_caller("http://fake/mcp")
        for _ in range(2):
            try:
                caller.call("t1", {})
            except Exception:
                pass
    # 业务异常不应重建连接；但 mock 抛的是普通 RuntimeError 未分类，会重建
    assert counter["opened"] == 1, counter


def test_server_timeout_error_does_not_rebuild_session():
    from fare_radar.source import McpTimeoutError

    counter = {"opened": 0, "closed": 0}

    def fake_client(endpoint):
        return _Ctx(counter)

    class TimeoutSession(_FakeSession):
        async def call_tool(self, name, arguments):
            class Result:
                isError = True
                is_error = True
                content = [type("B", (), {"text": "context deadline exceeded"})()]
                structuredContent = None
            return Result()

    with patch("fare_radar.source.streamable_http_client", fake_client), \
         patch("fare_radar.source.ClientSession", lambda r, w: TimeoutSession()):
        caller = make_mcp_caller("http://fake/mcp")
        for _ in range(2):
            try:
                caller.call("t1", {})
            except McpTimeoutError:
                pass
    assert counter["opened"] == 1, counter
