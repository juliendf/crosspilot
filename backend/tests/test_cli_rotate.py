"""Tests for `python -m cli rotate-ai-key` (issue #36).

The command must re-encrypt the stored AI provider key (app_settings row
``ai_config``) from the old encryption key to the new one, fail cleanly with
exit code 1 on a wrong --from-key, and handle rows with nothing to rotate.
"""

import pytest

from config import reset_settings_cache
from db.models import AppSetting
from db.session import get_db_session
from services import ai_settings_service
from services.ai_settings_service import AI_SETTINGS_KEY

from cli import main as cli_main


OLD_KEY = "old-encryption-key-0123456789abcdef"
NEW_KEY = "new-encryption-key-0123456789abcdef"


def _set_env(monkeypatch, ai_key=None, secret_key=None):
    monkeypatch.delenv("AI_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("SECRET_KEY", raising=False)
    if ai_key is not None:
        monkeypatch.setenv("AI_ENCRYPTION_KEY", ai_key)
    if secret_key is not None:
        monkeypatch.setenv("SECRET_KEY", secret_key)
    reset_settings_cache()


def _put_encrypted_key(token, **extra):
    with get_db_session() as session:
        row = session.merge(
            AppSetting(key=AI_SETTINGS_KEY, value_json={"provider": "gemini", **extra})
        )
        row.value_json = {"provider": "gemini", "api_key_encrypted": token, **extra}
    ai_settings_service.invalidate_ai_config_cache()


def _get_row():
    with get_db_session() as session:
        row = session.get(AppSetting, AI_SETTINGS_KEY)
        return None if row is None else row.value_json


def _encrypt_under(secret: str, plaintext: str) -> str:
    return (
        ai_settings_service.fernet_from_secret(secret)
        .encrypt(plaintext.encode("utf-8"))
        .decode("utf-8")
    )


@pytest.fixture(autouse=True)
def _clean_settings_row():
    with get_db_session() as session:
        row = session.get(AppSetting, AI_SETTINGS_KEY)
        if row is not None:
            session.delete(row)
            session.commit()
    ai_settings_service.invalidate_ai_config_cache()
    yield
    with get_db_session() as session:
        row = session.get(AppSetting, AI_SETTINGS_KEY)
        if row is not None:
            session.delete(row)
            session.commit()
    ai_settings_service.invalidate_ai_config_cache()


class TestRotateAiKey:
    def test_reencrypts_stored_key(self, monkeypatch, capsys):
        _set_env(monkeypatch, ai_key=None, secret_key=None)
        _put_encrypted_key(_encrypt_under(OLD_KEY, "sk-live-key"))

        exit_code = cli_main(
            ["rotate-ai-key", "--from-key", OLD_KEY, "--to-key", NEW_KEY]
        )
        assert exit_code == 0

        stored = _get_row()
        # Old key no longer decrypts it...
        with pytest.raises(Exception):
            ai_settings_service.fernet_from_secret(OLD_KEY).decrypt(
                stored["api_key_encrypted"].encode("utf-8")
            )
        # ...but the new key does, and recovers the original plaintext.
        plaintext = ai_settings_service.fernet_from_secret(NEW_KEY).decrypt(
            stored["api_key_encrypted"].encode("utf-8")
        ).decode("utf-8")
        assert plaintext == "sk-live-key"

    def test_reencrypt_with_env_ai_encryption_key(self, monkeypatch):
        """Without --to-key, the configured AI_ENCRYPTION_KEY is the target."""
        _set_env(monkeypatch, ai_key=NEW_KEY, secret_key=None)
        _put_encrypted_key(_encrypt_under(OLD_KEY, "sk-env-target"))

        exit_code = cli_main(["rotate-ai-key", "--from-key", OLD_KEY])
        assert exit_code == 0
        assert (
            ai_settings_service.fernet_from_secret(NEW_KEY)
            .decrypt(_get_row()["api_key_encrypted"].encode("utf-8"))
            .decode("utf-8")
            == "sk-env-target"
        )

    def test_wrong_from_key_fails_with_exit_1(self, monkeypatch, capsys):
        _set_env(monkeypatch, ai_key=NEW_KEY, secret_key=None)
        _put_encrypted_key(_encrypt_under(OLD_KEY, "sk-live-key"))

        exit_code = cli_main(
            ["rotate-ai-key", "--from-key", "wrong-key-0123456789abcdef", "--to-key", NEW_KEY]
        )
        assert exit_code == 1
        assert "decryption" in capsys.readouterr().err.lower()
        # The stored token is untouched (transaction rolled back).
        assert (
            ai_settings_service.fernet_from_secret(OLD_KEY)
            .decrypt(_get_row()["api_key_encrypted"].encode("utf-8"))
            .decode("utf-8")
            == "sk-live-key"
        )

    def test_missing_row_is_graceful(self, monkeypatch, capsys):
        _set_env(monkeypatch, ai_key=NEW_KEY, secret_key=None)
        exit_code = cli_main(["rotate-ai-key", "--from-key", OLD_KEY])
        assert exit_code == 0
        assert "nothing to re-encrypt" in capsys.readouterr().out.lower()

    def test_row_without_encrypted_key_is_graceful(self, monkeypatch, capsys):
        _set_env(monkeypatch, ai_key=NEW_KEY, secret_key=None)
        with get_db_session() as session:
            session.merge(AppSetting(key=AI_SETTINGS_KEY, value_json={"provider": "gemini"}))
        ai_settings_service.invalidate_ai_config_cache()

        exit_code = cli_main(["rotate-ai-key", "--from-key", OLD_KEY])
        assert exit_code == 0
        assert "nothing to re-encrypt" in capsys.readouterr().out.lower()

    def test_missing_from_key_fails(self, monkeypatch):
        _set_env(monkeypatch, ai_key=NEW_KEY, secret_key=None)
        exit_code = cli_main(["rotate-ai-key", "--from-key", "   "])
        assert exit_code == 1

    def test_no_target_key_fails(self, monkeypatch, capsys):
        _set_env(monkeypatch, ai_key=None, secret_key=None)
        with get_db_session() as session:
            session.merge(
                AppSetting(
                    key=AI_SETTINGS_KEY,
                    value_json={"api_key_encrypted": _encrypt_under(OLD_KEY, "sk-x")},
                )
            )
        # In development the startup fallback would fill SECRET_KEY; simulate
        # an instance where both secrets are genuinely empty.
        from config import Settings

        empty_settings = Settings(environment="development")
        assert empty_settings.secret_key == ""
        assert empty_settings.ai_encryption_key is None
        monkeypatch.setattr("config.get_settings", lambda: empty_settings)

        exit_code = cli_main(["rotate-ai-key", "--from-key", OLD_KEY])
        assert exit_code == 1
        assert "AI_ENCRYPTION_KEY" in capsys.readouterr().err

    def test_short_target_key_fails(self, monkeypatch, capsys):
        _set_env(monkeypatch, ai_key="short", secret_key=None)
        with get_db_session() as session:
            session.merge(
                AppSetting(
                    key=AI_SETTINGS_KEY,
                    value_json={"api_key_encrypted": _encrypt_under(OLD_KEY, "sk-x")},
                )
            )
        exit_code = cli_main(["rotate-ai-key", "--from-key", OLD_KEY])
        assert exit_code == 1
        assert "32 characters" in capsys.readouterr().err

    def test_rotated_key_roundtrip_through_service(self, monkeypatch):
        """End to end: after rotation, decrypt_api_key works with the new env key."""
        _set_env(monkeypatch, ai_key=OLD_KEY, secret_key=None)
        _put_encrypted_key(ai_settings_service.encrypt_api_key("sk-roundtrip"))

        exit_code = cli_main(
            ["rotate-ai-key", "--from-key", OLD_KEY, "--to-key", NEW_KEY]
        )
        assert exit_code == 0

        _set_env(monkeypatch, ai_key=NEW_KEY, secret_key=None)
        assert ai_settings_service.decrypt_api_key(_get_row()["api_key_encrypted"]) == "sk-roundtrip"

        _set_env(monkeypatch, ai_key=OLD_KEY, secret_key=None)
        assert ai_settings_service.decrypt_api_key(_get_row()["api_key_encrypted"]) is None
