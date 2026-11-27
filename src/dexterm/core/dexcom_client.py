from typing import List, Optional, Protocol
from pydexcom import Dexcom
from ..utils.yaml_utils import YAMLSerializableEnum

from ruamel.yaml import YAML, yaml_object

yaml = YAML()


@yaml_object(yaml)
class GlucoseUnit(str, YAMLSerializableEnum):
    mmol_l = "mmol_l"
    mg_dl = "mg_dl"

    @property
    def label(self) -> str:
        return {"mmol_l": "mmol/L", "mg_dl": "mg/dL"}[self.value]


@yaml_object(yaml)
class UserRegion(str, YAMLSerializableEnum):
    US = "us"
    OUS = "ous"
    JP = "jp"


# Structural type for dexterm.core.settings.Credentials, which can't be
# imported here without a circular import.
class Credentials(Protocol):
    client_username: Optional[str]
    client_password: Optional[str]
    user_region: Optional[UserRegion]

    @property
    def missing_fields(self) -> List[str]: ...


class DexcomClient:
    def __init__(self, credentials: Credentials) -> None:
        missing = credentials.missing_fields
        if missing:
            msg = f"Missing credentials: {', '.join(missing)}"
            raise ValueError(msg)
        self.dexcom = Dexcom(
            username=credentials.client_username,
            password=credentials.client_password,  # type: ignore
            region=credentials.user_region,  # type: ignore
        )

    def fetch_latest_glucose(self):
        return self.dexcom.get_latest_glucose_reading()
