import pytest

from fare_radar.config import ConfigError, load_settings


def test_rejects_invalid_user_id(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: XIAOYANYA115\n    user_id: 'abc123'\n    name: 测试\n    xsec_token: t\n"
    )
    env = {"FR_WEBHOOK_PLATFORM": "wecom", "FR_WEBHOOK_URL": "https://example.com/hook"}
    with pytest.raises(ConfigError, match="user_id"):
        load_settings(tmp_path, env)


def test_skips_unresolved_entries(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n"
        "  - handle: XIAOYANYA115\n    user_id: '6123689e000000000100930d'\n"
        "    name: A\n    xsec_token: tok\n"
        "  - handle: flightsfinder\n    user_id: ''\n    name: B\n    xsec_token: ''\n"
    )
    env = {"FR_WEBHOOK_PLATFORM": "wecom", "FR_WEBHOOK_URL": "https://example.com/hook"}
    s = load_settings(tmp_path, env)
    assert len(s.bloggers) == 1
    assert s.bloggers[0].handle == "XIAOYANYA115"


def test_loads_valid_settings(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: XIAOYANYA115\n    user_id: '6123689e000000000100930d'\n"
        "    name: 博主A\n    xsec_token: tok\n"
    )
    env = {"FR_WEBHOOK_PLATFORM": "wecom", "FR_WEBHOOK_URL": "https://example.com/hook"}
    s = load_settings(tmp_path, env)
    assert s.bloggers[0].handle == "XIAOYANYA115"
    assert s.bloggers[0].user_id == "6123689e000000000100930d"
    assert s.interval_seconds == 1800


def test_empty_webhook_url_allowed(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: XIAOYANYA115\n    user_id: '6123689e000000000100930d'\n"
        "    name: A\n    xsec_token: tok\n"
    )
    env = {"FR_WEBHOOK_PLATFORM": "wecom", "FR_WEBHOOK_URL": ""}
    s = load_settings(tmp_path, env)
    assert s.webhook_url == ""


def test_llm_settings_from_env(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: X\n    user_id: '430498871700000000000000'\n"
        "    name: X\n    xsec_token: t\n", encoding="utf-8",
    )
    s = load_settings(tmp_path, {
        "FR_LLM_ENDPOINT": "http://host.docker.internal:7863/v1",
        "FR_LLM_MODEL": "cn:glm-5.3-flash",
        "FR_LLM_API_KEY": "sk-test",
    })
    assert s.llm_endpoint == "http://host.docker.internal:7863/v1"
    assert s.llm_model == "cn:glm-5.3-flash"
    assert s.llm_api_key == "sk-test"


def test_llm_settings_defaults(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: X\n    user_id: '430498871700000000000000'\n"
        "    name: X\n    xsec_token: t\n", encoding="utf-8",
    )
    s = load_settings(tmp_path, {})
    assert s.llm_endpoint == ""
    assert s.llm_model == "cn:glm-5.3-flash"
    assert s.llm_api_key is None


def test_pacing_settings_from_env(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: X\n    user_id: '430498871700000000000000'\n"
        "    name: X\n    xsec_token: t\n", encoding="utf-8",
    )
    s = load_settings(tmp_path, {
        "FR_LOW_TIER_EVERY": "4",
        "FR_JITTER_RATIO": "0.3",
    })
    assert s.low_tier_every == 4
    assert abs(s.jitter_ratio - 0.3) < 1e-9
    assert s.interval_seconds == 1800


def test_pacing_settings_defaults(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: X\n    user_id: '430498871700000000000000'\n"
        "    name: X\n    xsec_token: t\n", encoding="utf-8",
    )
    s = load_settings(tmp_path, {})
    assert s.low_tier_every == 3
    assert abs(s.jitter_ratio - 0.2) < 1e-9


def _bloggers_yaml(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: X\n    user_id: '430498871700000000000000'\n"
        "    name: X\n    xsec_token: t\n", encoding="utf-8",
    )


def test_highlight_travel_from_env(tmp_path):
    _bloggers_yaml(tmp_path)
    s = load_settings(tmp_path, {"FR_HIGHLIGHT_TRAVEL": " 2027-五一, 2027-国庆 ,"})
    assert s.highlight_travel == ("2027-五一", "2027-国庆")


def test_highlight_travel_empty_by_default(tmp_path):
    _bloggers_yaml(tmp_path)
    assert load_settings(tmp_path, {}).highlight_travel == ()
    assert load_settings(tmp_path, {"FR_HIGHLIGHT_TRAVEL": "  ,  "}).highlight_travel == ()


def test_disabled_blogger_not_monitored(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n"
        "  - handle: A\n    user_id: '6123689e000000000100930d'\n"
        "    name: A\n    xsec_token: t\n"
        "  - handle: B\n    user_id: '5ac18d7f11be100b0162af2a'\n"
        "    name: B\n    xsec_token: t\n    enabled: false\n"
    )
    env = {"FR_WEBHOOK_PLATFORM": "wecom", "FR_WEBHOOK_URL": "https://example.com/hook"}
    s = load_settings(tmp_path, env)
    assert len(s.bloggers) == 1
    assert s.bloggers[0].handle == "A"
