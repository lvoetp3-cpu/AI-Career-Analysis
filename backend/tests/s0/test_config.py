import pytest

from app.core.config import ConfigError, load_settings

BASE = {
    "SUPABASE_URL": "https://abc.supabase.co/",
    "SUPABASE_ANON_KEY": "anon-value-1",
    "SUPABASE_SERVICE_KEY": "service-value-2",
    "ANTHROPIC_API_KEY": "anthropic-value-3",
    "CLAUDE_MODEL": "some-model",
}


def test_loads_with_defaults():
    s = load_settings(BASE)
    assert s.supabase_url == "https://abc.supabase.co"
    assert (s.rate_limit_parse_per_day, s.rate_limit_analysis_per_day) == (5, 10)
    assert s.llm_timeout_seconds == 90 and s.allowed_origins == ()


def test_missing_vars_are_named():
    env = {k: v for k, v in BASE.items() if k not in ("SUPABASE_SERVICE_KEY", "CLAUDE_MODEL")}
    with pytest.raises(ConfigError) as e:
        load_settings(env)
    msg = str(e.value)
    assert "SUPABASE_SERVICE_KEY" in msg and "CLAUDE_MODEL" in msg and "ANTHROPIC_API_KEY" not in msg


def test_blank_value_counts_as_missing():
    with pytest.raises(ConfigError, match="ANTHROPIC_API_KEY"):
        load_settings({**BASE, "ANTHROPIC_API_KEY": "  "})


def test_secrets_never_in_repr_or_errors():
    s = load_settings(BASE)
    text = repr(s)
    for secret in ("anon-value-1", "service-value-2", "anthropic-value-3"):
        assert secret not in text
    with pytest.raises(ConfigError) as e:
        load_settings({**BASE, "RATE_LIMIT_PARSE_PER_DAY": "abc-secret"})
    assert "abc-secret" not in str(e.value) and "RATE_LIMIT_PARSE_PER_DAY" in str(e.value)


def test_overrides_and_origins():
    s = load_settings({**BASE, "RATE_LIMIT_PARSE_PER_DAY": "2", "RATE_LIMIT_ANALYSIS_PER_DAY": "3",
                       "ALLOWED_ORIGINS": "http://localhost:5500/, https://app.example.com"})
    assert (s.rate_limit_parse_per_day, s.rate_limit_analysis_per_day) == (2, 3)
    assert s.allowed_origins == ("http://localhost:5500", "https://app.example.com")


@pytest.mark.parametrize("extra", [{"ALLOWED_ORIGINS": "*"}, {"ALLOWED_ORIGINS": "localhost:5500"},
                                   {"SUPABASE_URL": "abc.supabase.co"}, {"RATE_LIMIT_PARSE_PER_DAY": "0"}])
def test_invalid_values_rejected(extra):
    with pytest.raises(ConfigError):
        load_settings({**BASE, **extra})


def test_create_app_exits_with_variable_name(monkeypatch, tmp_path):
    from app.main import create_app

    for k in BASE:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)  # do not read the real .env
    with pytest.raises(SystemExit) as e:
        create_app()
    assert "SUPABASE_URL" in str(e.value)
