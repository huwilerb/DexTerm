import os
import tempfile

# Point platformdirs to a throwaway location *before* dexterm is imported, so
# importing dexterm.core.config never touches the real user directories.
_tmp = tempfile.mkdtemp(prefix="dexterm-tests-")
for var in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME"):
    os.environ[var] = os.path.join(_tmp, var.lower())

import pytest  # noqa: E402

from dexterm.cli import settings as cli_settings  # noqa: E402
from dexterm.core import config as core_config  # noqa: E402
from dexterm.core import data as core_data  # noqa: E402
from dexterm.core import settings as core_settings  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Give each test its own settings/cache files and a clean environment."""
    settings_file = tmp_path / "settings.yaml"
    glucose_file = tmp_path / "glucose_data.json"
    monkeypatch.setattr(core_settings, "SETTINGS_FILE_PATH", settings_file)
    monkeypatch.setattr(cli_settings, "SETTINGS_FILE_PATH", settings_file)
    monkeypatch.setattr(core_data, "GLUCOSE_FILE_PATH", glucose_file)
    monkeypatch.setattr(core_config, "WATCH_STATE_FILE_PATH", tmp_path / "watch_state.json")
    monkeypatch.setattr(core_config, "HISTORY_FILE_PATH", tmp_path / "history.db")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg_config"))
    monkeypatch.setitem(cli_settings.state, "verbose", False)
    monkeypatch.delenv(core_settings.ENV_USERNAME_KEY, raising=False)
    monkeypatch.delenv(core_settings.ENV_PASSWORD_KEY, raising=False)
    return tmp_path


@pytest.fixture
def envfile(tmp_path):
    path = tmp_path / "creds.env"
    path.write_text("DEXTERM_USERNAME=bob\nDEXTERM_PASSWORD=secret123\n")
    return path
