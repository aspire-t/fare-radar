from fare_radar.config import load_settings


def _cfg(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: H\n    user_id: '6123689e000000000100930d'\n"
        "    name: A\n    xsec_token: t\n"
    )


def test_quiet_defaults(tmp_path):
    _cfg(tmp_path)
    s = load_settings(tmp_path, {"FR_WEBHOOK_URL": "", "FR_WEBHOOK_PLATFORM": "feishu"})
    assert s.quiet_start == 1
    assert s.quiet_end == 8
    assert s.timezone == "Asia/Shanghai"


def test_quiet_overridable_and_disable(tmp_path):
    _cfg(tmp_path)
    s = load_settings(
        tmp_path,
        {
            "FR_WEBHOOK_PLATFORM": "feishu",
            "FR_QUIET_START": "0",
            "FR_QUIET_END": "0",
            "FR_TIMEZONE": "UTC",
        },
    )
    assert s.quiet_start == 0 and s.quiet_end == 0
    assert s.timezone == "UTC"
