from dataclasses import MISSING, dataclass, field, fields, is_dataclass, replace
from typing import Any, List, Literal, Optional, Tuple
from pathlib import Path
import os
import rich.repr
from dotenv import dotenv_values
from ruamel.yaml import YAML, yaml_object

from dexterm.core.config import SETTINGS_FILE_PATH, TARGET_HIGH_MG_DL, TARGET_LOW_MG_DL
from dexterm.core.dexcom_client import GlucoseUnit, UserRegion
from dexterm.core.units import format_value


yaml = YAML()


ENV_USERNAME_KEY = "DEXTERM_USERNAME"
ENV_PASSWORD_KEY = "DEXTERM_PASSWORD"


@yaml_object(yaml)
@dataclass
class Credentials:
    """Store all credentials settings and logic.

    Values coming from the environment (DEXTERM_USERNAME / DEXTERM_PASSWORD)
    or from the env file are never stored on this object: they are applied on
    a copy returned by `resolved()`, so they can't end up in the settings file.
    """

    envfile_path: Optional[str] = None
    client_username: Optional[str] = None
    client_password: Optional[str] = None
    user_region: Optional[UserRegion] = None

    def resolved(self) -> "Credentials":
        """Return a copy with the environment and env file values applied.

        Priority: process environment > env file > settings file.
        """
        creds = replace(self)
        values = {}
        if self.envfile_path is not None:
            path = Path(self.envfile_path)
            if not path.is_file():
                msg = f"Provided envfile does not exist: {self.envfile_path}"
                raise FileNotFoundError(msg)
            values = dotenv_values(path)

        username = os.getenv(ENV_USERNAME_KEY, values.get(ENV_USERNAME_KEY))
        password = os.getenv(ENV_PASSWORD_KEY, values.get(ENV_PASSWORD_KEY))

        if username is not None:
            creds.client_username = username
        if password is not None:
            creds.client_password = password

        return creds

    @property
    def missing_fields(self) -> List[str]:
        missing = []
        if self.client_username is None:
            missing.append("username")
        if self.client_password is None:
            missing.append("password")
        if self.user_region is None:
            missing.append("user region")
        return missing

    @property
    def is_valid(self) -> bool:
        return not self.missing_fields


@yaml_object(yaml)
@dataclass
class Metrics:
    """Store all metrics settings (glucose values in mg/dL)"""

    glucose_unit: GlucoseUnit = GlucoseUnit.mg_dl
    target_low_mg_dl: int = TARGET_LOW_MG_DL
    target_high_mg_dl: int = TARGET_HIGH_MG_DL


@yaml_object(yaml)
@dataclass
class Alarms:
    """Alarm settings (glucose values in mg/dL)"""

    urgent_low_mg_dl: int = 55  # always enabled
    low_enabled: bool = True
    low_mg_dl: int = 70
    high_enabled: bool = True
    high_mg_dl: int = 250
    fast_change_enabled: bool = False
    stale_enabled: bool = True
    stale_minutes: int = 20
    notify_recovery: bool = True
    desktop_enabled: bool = True
    command: Optional[str] = None


@yaml_object(yaml)
@dataclass
class Settings:
    credentials: Credentials = field(default_factory=Credentials)
    metrics: Metrics = field(default_factory=Metrics)
    alarms: Alarms = field(default_factory=Alarms)

    def __rich_repr__(self) -> rich.repr.Result:
        envfile_path = self.credentials.envfile_path
        try:
            creds = self.credentials.resolved()
        except FileNotFoundError:
            creds = self.credentials

        if envfile_path is None:
            yield "Env file set", False
        else:
            yield "Env file set", True
            yield "Env file path", envfile_path
            yield "Env file exists", Path(envfile_path).is_file()

        username = creds.client_username
        if username is None:
            yield "Username set", False
        else:
            yield "Username set", True
            yield "Username value", username

        yield "Password set", creds.client_password is not None

        user_region = creds.user_region
        if user_region is None:
            yield "User region set", False
        else:
            yield "User region set", True
            yield "User region value", user_region.value

        yield "Credentials validity", creds.is_valid
        yield "Glucose unit value", self.metrics.glucose_unit.value
        unit = self.metrics.glucose_unit
        yield "Target range", (
            f"{format_value(self.metrics.target_low_mg_dl, unit)}-"
            f"{format_value(self.metrics.target_high_mg_dl, unit)} {unit.label}"
        )


def write_user_settings(settings: Settings) -> None:
    with SETTINGS_FILE_PATH.open("w") as f:
        yaml.dump(settings, f)


def get_settings() -> Settings:
    """Get the settings as an object"""
    if not SETTINGS_FILE_PATH.exists():
        return Settings()
    with SETTINGS_FILE_PATH.open("r") as f:
        data = yaml.load(f)

    if data is None:
        return Settings()
    _fill_missing_fields(data)
    return data


def _fill_missing_fields(obj: Any) -> None:
    """Give default values to fields missing from an older settings file.

    ruamel builds dataclasses without calling __init__, so a field added
    after the file was written (a new section, a new option) would be missing.
    """
    if not is_dataclass(obj):
        return
    for item in fields(obj):
        if item.name not in vars(obj):
            if item.default is not MISSING:
                value = item.default
            elif item.default_factory is not MISSING:
                value = item.default_factory()
            else:
                continue
            setattr(obj, item.name, value)
        _fill_missing_fields(getattr(obj, item.name))


def update_settings(
    componant: Literal["credentials", "metrics", "alarms"],
    key: str,
    new_value: Any,
) -> Tuple[Any, Any]:
    """Update a key of settings"""

    settings = get_settings()
    comp = getattr(settings, componant, None)
    if comp is None:
        raise ValueError

    value = getattr(comp, key, "key_error")

    if value == "key_error":
        raise ValueError

    setattr(comp, key, new_value)
    setattr(settings, componant, comp)

    write_user_settings(settings)

    return (value, new_value)


if __name__ == "__main__":
    settings = get_settings()
    print(settings)
