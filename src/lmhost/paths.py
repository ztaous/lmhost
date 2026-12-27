import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

HOME = Path.home()


def _xdg(var, default):
    return Path(os.environ.get(var) or HOME / default)


CONFIG = _xdg("XDG_CONFIG_HOME", ".config") / "lmhost" / "config.toml"
UNITS = _xdg("XDG_CONFIG_HOME", ".config") / "systemd" / "user"
OPENCODE = _xdg("XDG_CONFIG_HOME", ".config") / "opencode"
DATA = _xdg("XDG_DATA_HOME", ".local/share") / "lmhost"
APP = DATA / "app"
BUILDS = DATA / "builds"
SRC = DATA / "src"
RESULTS = DATA / "results"
LOGS = DATA / "logs"
MODELS = HOME / "models" / "lmhost"
BIN = HOME / ".local" / "bin" / "lmhost"


def short(path):
    text, home = str(path), str(HOME)
    return "~" + text[len(home) :] if text == home or text.startswith(home + "/") else text


def runtime():
    return Path(os.environ.get("XDG_RUNTIME_DIR") or DATA / "run") / "lmhost"
