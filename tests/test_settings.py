import pytest

from dexterm.core import settings as core_settings
from dexterm.core.dexcom_client import GlucoseUnit, UserRegion
from dexterm.core.settings import Credentials, get_settings, update_settings


def test_defaults_when_no_file():
    settings = get_settings()
    assert settings.credentials.client_username is None
    assert settings.metrics.glucose_unit is GlucoseUnit.mg_dl


def test_enums_roundtrip_through_yaml():
    update_settings("credentials", "user_region", UserRegion.OUS)
    update_settings("metrics", "glucose_unit", GlucoseUnit.mmol_l)

    settings = get_settings()
    assert settings.credentials.user_region is UserRegion.OUS
    assert settings.metrics.glucose_unit is GlucoseUnit.mmol_l


def test_update_settings_rejects_unknown_key():
    with pytest.raises(ValueError):
        update_settings("credentials", "nope", "x")


def test_resolved_applies_envfile(envfile):
    creds = Credentials(envfile_path=str(envfile), user_region=UserRegion.US)
    resolved = creds.resolved()

    assert resolved.client_username == "bob"
    assert resolved.client_password == "secret123"
    assert resolved.is_valid
    # The original object is left untouched
    assert creds.client_password is None


def test_process_env_wins_over_envfile(envfile, monkeypatch):
    monkeypatch.setenv(core_settings.ENV_PASSWORD_KEY, "from-env")
    creds = Credentials(envfile_path=str(envfile))
    assert creds.resolved().client_password == "from-env"


def test_resolved_with_missing_envfile_raises(tmp_path):
    creds = Credentials(envfile_path=str(tmp_path / "missing.env"))
    with pytest.raises(FileNotFoundError):
        creds.resolved()


def test_envfile_secrets_are_never_written(envfile):
    update_settings("credentials", "envfile_path", str(envfile))
    # Any later update used to dump the env file values into settings.yaml
    update_settings("credentials", "user_region", UserRegion.OUS)

    content = core_settings.SETTINGS_FILE_PATH.read_text()
    assert "secret123" not in content
    assert "bob" not in content


def test_missing_fields():
    creds = Credentials(client_username="bob")
    assert creds.missing_fields == ["password", "user region"]
    assert not creds.is_valid


def test_older_settings_file_gets_new_defaults():
    core_settings.SETTINGS_FILE_PATH.write_text(
        "!Settings\n"
        "credentials: !Credentials\n"
        "  user_region: !UserRegion OUS\n"
        "metrics: !Metrics\n"
        "  glucose_unit: !GlucoseUnit mmol_l\n"
    )

    settings = get_settings()

    assert settings.metrics.glucose_unit is GlucoseUnit.mmol_l
    assert settings.metrics.target_low_mg_dl == 70
    assert settings.alarms.low_mg_dl == 70
    assert settings.alarms.command is None
    # and it can be updated and saved again
    update_settings("alarms", "high_mg_dl", 240)
    assert get_settings().alarms.high_mg_dl == 240
    assert get_settings().credentials.user_region is UserRegion.OUS
