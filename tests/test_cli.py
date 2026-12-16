from fare_radar.cli import main
from fare_radar.watcher import RunResult


def test_cli_once_invokes_run_once(monkeypatch, tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: XIAOYANYA115\n    user_id: '6123689e000000000100930d'\n"
        "    name: 博主A\n    xsec_token: tok\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("FR_WEBHOOK_PLATFORM", "wecom")
    monkeypatch.setenv("FR_WEBHOOK_URL", "https://example.com/hook")
    called = []
    monkeypatch.setattr(
        "fare_radar.cli.run_once",
        lambda *a, **k: (called.append(True), RunResult(0, False))[1],
    )
    rc = main(["--once", "--config", str(tmp_path)])
    assert rc == 0 and called


def test_log_notifier_noop(caplog):
    from fare_radar.cli import make_post
    post = make_post("")
    with caplog.at_level("INFO"):
        post("", {"msgtype": "text"})
    assert "notification(noop)" in caplog.text


def test_check_handles_unavailable_mcp(monkeypatch):
    from fare_radar import cli
    from fare_radar.source import McpUnavailableError

    class BrokenSource:
        def check_login(self):
            raise McpUnavailableError("down")

    monkeypatch.setattr(cli, "McpNoteSource", lambda _caller: BrokenSource())
    monkeypatch.setattr(cli, "make_mcp_caller", lambda _endpoint: object())
    assert cli.main(["--check"]) == 1
