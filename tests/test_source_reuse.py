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
