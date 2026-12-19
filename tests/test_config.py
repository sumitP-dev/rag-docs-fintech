"""Config tests. They never read the developer's real .env (_env_file=None)."""

from urllib.parse import urlparse

import pytest
from pydantic import ValidationError

from findocs.config import Settings

# Clearly fake test values — not real credentials.
FAKE_PW = "test/pw+with=specials"
FAKE_KEY = "sk-ant-test-not-a-real-key"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    # Real env vars on the dev machine must not leak into these tests.
    for var in ("POSTGRES_PASSWORD", "ANTHROPIC_API_KEY", "LLM_MODEL", "POSTGRES_USER"):
        monkeypatch.delenv(var, raising=False)


def make(**overrides):
    values = {"postgres_password": FAKE_PW, "llm_model": "test-model"} | overrides
    return Settings(_env_file=None, **values)


def test_secrets_are_masked_in_repr_and_str():
    s = make(anthropic_api_key=FAKE_KEY)
    for text in (repr(s), str(s), str(s.model_dump())):
        assert FAKE_PW not in text
        assert FAKE_KEY not in text


@pytest.mark.parametrize("pw", ["change-me", "CHANGE-ME", "password", "  ", ""])
def test_placeholder_password_is_rejected(pw):
    with pytest.raises(ValidationError, match="placeholder"):
        make(postgres_password=pw)


def test_error_message_does_not_echo_the_password():
    with pytest.raises(ValidationError) as exc:
        make(postgres_password="change-me")
    assert "change-me" not in str(exc.value)


def test_llm_model_is_required_not_hardcoded():
    with pytest.raises(ValidationError, match="llm_model"):
        Settings(_env_file=None, postgres_password=FAKE_PW)


def test_empty_api_key_means_not_set():
    assert make(anthropic_api_key="").anthropic_api_key is None


def test_dsn_url_encodes_password_with_special_chars():
    parsed = urlparse(make().database_dsn())
    assert parsed.hostname == "localhost"
    assert parsed.port == 5433
    assert parsed.path == "/findocs"
    assert "/" not in parsed.password and "+" not in parsed.password


def test_settings_read_from_env(monkeypatch):
    monkeypatch.setenv("POSTGRES_PASSWORD", FAKE_PW)
    monkeypatch.setenv("LLM_MODEL", "from-env")
    s = Settings(_env_file=None)
    assert s.llm_model == "from-env"


def test_invalid_port_rejected():
    with pytest.raises(ValidationError):
        make(postgres_port=70000)
