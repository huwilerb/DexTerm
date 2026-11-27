from pathlib import Path

from platformdirs import user_cache_dir, user_config_dir

APP_NAME = "dexterm"
CONFIG_DIR = Path(user_config_dir(APP_NAME, ensure_exists=True))
CACHE_DIR = Path(user_cache_dir(APP_NAME, ensure_exists=True))

GLUCOSE_FILE = "glucose_data.json"
SETTINGS_FILE = "settings.yaml"

GLUCOSE_FILE_PATH = CACHE_DIR.joinpath(GLUCOSE_FILE)
SETTINGS_FILE_PATH = CONFIG_DIR.joinpath(SETTINGS_FILE)


CLIENT_UPDATE_INTERVAL_MINUTES = 5
