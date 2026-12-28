import concurrent.futures

from fare_radar.source import LoginExpiredError, McpNoteSource, TokenExpiredError, _tool_result_to_python
from fare_radar.config import Blogger


class _ToolResult:
    def __init__(self, text, is_error=False, structured=None):
        self.content = [type("Block", (), {"text": text})()]
        self.isError = is_error
        self.structuredContent = structured


def test_tool_result_error_raises_login_expired():
    try:
        _tool_result_to_python(_ToolResult("not logged in", is_error=True))
    except LoginExpiredError:
        return
    except Exception as exc:
        raise AssertionError(f"expected LoginExpiredError, got {type(exc)}") from exc
    raise AssertionError("expected LoginExpiredError")


def test_tool_result_error_raises_token_expired():
    try:
        _tool_result_to_python(_ToolResult("xsec_token expired", is_error=True))
    except TokenExpiredError:
        return
    except Exception as exc:
        raise AssertionError(f"expected TokenExpiredError, got {type(exc)}") from exc
    raise AssertionError("expected TokenExpiredError")


def test_tool_result_error_raises_timeout():
    from fare_radar.source import McpTimeoutError

    try:
        _tool_result_to_python(_ToolResult("context deadline exceeded", is_error=True))
    except McpTimeoutError:
        return
    except Exception as exc:
        raise AssertionError(f"expected McpTimeoutError, got {type(exc)}") from exc
    raise AssertionError("expected McpTimeoutError")


def test_check_login_panic_timeout_is_not_login_expired():
    from fare_radar.source import McpTimeoutError

    text = "工具 check_login_status 执行时发生内部错误: context deadline exceeded"
    try:
        _tool_result_to_python(_ToolResult(text, is_error=True))
    except McpTimeoutError:
        return
    except Exception as exc:
        raise AssertionError(f"expected McpTimeoutError, got {type(exc)}") from exc
    raise AssertionError("expected McpTimeoutError")


def test_check_login_panic_network_error_is_unavailable_not_login_expired():
    import pytest
    from fare_radar.source import McpUnavailableError, McpNoteSource

    text = "工具 check_login_status 执行时发生内部错误: navigation failed: net::ERR_NAME_NOT_RESOLVED"

    class ErrorCaller:
        def call(self, name, arguments):
            return _tool_result_to_python(_ToolResult(text, is_error=True))

    with pytest.raises(McpUnavailableError):
        McpNoteSource(ErrorCaller()).check_login()

    # 非 error 结果里的同一条内部错误也不能被当成登录失效
    class RawCaller:
        def call(self, name, arguments):
            return {"raw": text}

    with pytest.raises(McpUnavailableError):
        McpNoteSource(RawCaller()).check_login()


def test_check_login_unknown_text_is_unavailable_not_logged_out():
    import pytest
    from fare_radar.source import McpNoteSource, McpUnavailableError

    class Caller:
        def call(self, name, arguments):
            return {"raw": "something unexpected"}

    with pytest.raises(McpUnavailableError):
        McpNoteSource(Caller()).check_login()


def test_caller_timeout_raises_timeout_error(monkeypatch):
    import asyncio
    from unittest.mock import patch

    import pytest
    from fare_radar.source import McpTimeoutError, make_mcp_caller

    monkeypatch.setenv("FR_MCP_TIMEOUT", "0.2")
    counter = {"opened": 0, "closed": 0}

    class Ctx:
        async def __aenter__(self):
            counter["opened"] += 1
            return (object(), object())

        async def __aexit__(self, *a):
            counter["closed"] += 1

    class SlowSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

        async def initialize(self):
            pass

        async def call_tool(self, name, arguments):
            await asyncio.sleep(0.6)

    with patch("fare_radar.source.streamable_http_client", lambda _e: Ctx()), \
         patch("fare_radar.source.ClientSession", lambda r, w: SlowSession()):
        caller = make_mcp_caller("http://fake/mcp")
        with pytest.raises(McpTimeoutError) as excinfo:
            caller.call("slow", {})
    assert "超时" in str(excinfo.value)
    assert counter["opened"] == counter["closed"]


def test_list_notes_detects_error_in_result():
    class FakeCaller:
        def call(self, name, arguments):
            return {"raw": "not logged in"}

    try:
        McpNoteSource(FakeCaller()).list_notes(Blogger("h", "6123689e000000000100930d", "n", "t"))
    except LoginExpiredError:
        return
    raise AssertionError("expected LoginExpiredError")


def test_unpack_transport_streams_handles_two_and_three():
    from fare_radar.source import _streams
    assert _streams(("r", "w"))[:2] == ("r", "w")
    assert _streams(("r", "w", "sid"))[:2] == ("r", "w")


def test_check_login_parses_chinese_text():
    class LoggedIn:
        def call(self, name, arguments):
            return {"raw": "✅ 已登录\n用户名: Secret-geek"}

    class LoggedOut:
        def call(self, name, arguments):
            return {"raw": "❌ 未登录\n\n请使用 get_login_qrcode 工具获取二维码进行登录。"}

    from fare_radar.source import McpNoteSource
    assert McpNoteSource(LoggedIn()).check_login() is True
    assert McpNoteSource(LoggedOut()).check_login() is False


def test_list_notes_parses_real_user_profile_shape():
    from fare_radar.config import Blogger
    from fare_radar.source import McpNoteSource
    from fare_radar.models import Note

    class Caller:
        def call(self, name, arguments):
            return {
                "userBasicInfo": {"redId": "XIAOYANYA115"},
                "feeds": [
                    {
                        "id": "6a324001000000001003fe5e",
                        "xsecToken": "ABB6OKw6=",
                        "noteCard": {"displayTitle": "去韩国照抄这份 APP 清单"},
                    }
                ],
            }

    notes = McpNoteSource(Caller()).list_notes(
        Blogger("XIAOYANYA115", "6123689e000000000100930d", "n", "t")
    )
    assert notes == [Note("6a324001000000001003fe5e", "6123689e000000000100930d", "去韩国照抄这份 APP 清单", "ABB6OKw6=")]


def test_check_login_raises_unavailable_on_mcp_error():
    import pytest
    from fare_radar.source import McpUnavailableError

    class BrokenCaller:
        def call(self, name, arguments):
            raise RuntimeError("connection reset")

    with pytest.raises(McpUnavailableError):
        McpNoteSource(BrokenCaller()).check_login()


def test_check_login_propagates_login_expired():
    import pytest
    from fare_radar.source import LoginExpiredError

    class LoginCaller:
        def call(self, name, arguments):
            raise LoginExpiredError("not logged in")

    with pytest.raises(LoginExpiredError):
        McpNoteSource(LoginCaller()).check_login()
