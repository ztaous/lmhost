"""The settings file: defaults, validation and rendering."""

import copy
import ipaddress
import json
import re
import tomllib
from pathlib import Path

from . import paths

ENGINES = ("strata", "llama")
BACKENDS = ("rocm", "vulkan")
QWEN4 = "qwen4"

DEFAULTS = {
    "model": QWEN4,
    "service": {"listen": "127.0.0.1:8080", "idle_stop": "15min"},
    "strata": {"kv": "int8", "cache_mib": 2048, "extra_args": []},
    "llama": {"backend": "rocm", "ubatch": 2048, "threads": 6, "cache_ram_mib": 2048, "extra_args": []},
    "gpu": {"build_target": "gfx1030", "hsa_override": "10.3.0"},
    "updates": {"check": "weekly", "keep_builds": 2, "pin_llama": "", "pin_strata": ""},
    "models": {},
}

PRESET = {
    "file": "",
    "name": "",
    "engine": "llama",
    "context": 32768,
    "thinking": False,
    "cpu_moe_layers": "auto",
}
BUILTIN = {
    QWEN4: {
        "file": "~/models/Qwen/Qwen4/Qwen4-35B-A3B-Q4_K_M.gguf",
        "name": "qwen4-35b-a3b",
        "engine": "strata",
        "context": 131072,
        "thinking": True,
        "cpu_moe_layers": 36,
    }
}
PRESET_NOTES = {
    "file": "GGUF model file",
    "name": "the model name clients send; default: the id",
    "engine": "strata | llama; Strata runs only Qwen4-35B-A3B Q4_K_M",
    "context": "context size in tokens",
    "thinking": "the chat template can turn thinking off (enable_thinking)",
    "cpu_moe_layers": 'llama: layers whose experts stay in RAM; "auto": llama.cpp fits the model',
}

NOTES = {
    "model": "the selected [models.<id>] preset",
    ("service", "listen"): "address the clients use; the engine uses the next port",
    ("service", "idle_stop"): "unload the model after this long without a request",
    ("strata", "kv"): "int8 | fp16: KV cache format; int8 takes half the memory",
    ("strata", "cache_mib"): "conversation cache in RAM",
    ("strata", "extra_args"): "more arguments for the Strata engine",
    ("llama", "backend"): "rocm | vulkan: the GPU backend of new builds; a change needs a rebuild",
    ("llama", "ubatch"): "prompt batch size",
    ("llama", "threads"): "CPU threads",
    ("llama", "cache_ram_mib"): "prompt cache in RAM",
    ("llama", "extra_args"): "more arguments for llama-server",
    ("gpu", "build_target"): "Fedora's rocBLAS has no gfx1032 kernels",
    ("gpu", "hsa_override"): "HSA_OVERRIDE_GFX_VERSION for the engines",
    ("updates", "check"): "weekly | off: a weekly desktop notice about new releases; never installs",
    (
        "updates",
        "keep_builds",
    ): "builds kept for each engine; the current, previous and new build always stay",
    ("updates", "pin_llama"): "a release tag here makes lmhost engine update skip llama.cpp",
    ("updates", "pin_strata"): "a release tag here makes lmhost engine update skip Strata",
}

MINIMUM = {
    ("model", "context"): 512,
    ("llama", "ubatch"): 1,
    ("llama", "threads"): 1,
    ("updates", "keep_builds"): 2,
}
TIME_SPAN = re.compile(r"^[1-9]\d*(s|sec|m|min|h|d)?(\d+(s|sec|m|min|h|d))*$")


class ConfigError(Exception):
    def __init__(self, message, line=None, path=None):
        super().__init__(message)
        self.message, self.line, self.path = message, line, path

    def __str__(self):
        where = f"{self.path or paths.CONFIG}" + (f":{self.line}" if self.line else "")
        return f"{where}: {self.message}"


def line_of(text, table, key=None):
    current = None
    for number, line in enumerate(text.splitlines(), 1):
        header = re.match(r"\s*\[\s*([^\]\s]+)\s*\]", line)
        if header:
            current = header.group(1)
            if key is None and current == table:
                return number
        elif key is not None and current == table and re.match(rf"\s*[\"']?{re.escape(key)}[\"']?\s*=", line):
            return number
    return None


def _type_name(value):
    if isinstance(value, list):
        return "a list of strings"
    return {str: "a string", int: "an integer", bool: "true or false"}[type(value)]


def _same_type(value, default):
    if isinstance(default, list):
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    return type(value) is type(default)


def _check_value(table, key, value):
    name = f"{table}.{key}" if table else key
    if key == "engine" and table and table.startswith("models.") and value not in ENGINES:
        return f"{name} must be one of: {', '.join(ENGINES)}"
    if name == "service.listen":
        host, _, port = value.rpartition(":")
        try:
            ipaddress.IPv4Address(host)
        except ValueError:
            return "service.listen must be IP:PORT, such as 127.0.0.1:8080"
        if not port.isdigit() or not 0 < int(port) < 65535:
            return "service.listen must be IP:PORT, with a port below 65535"
    if name == "strata.kv" and value not in ("int8", "fp16"):
        return "strata.kv must be int8 or fp16"
    if name == "llama.backend" and value not in BACKENDS:
        return "llama.backend must be rocm or vulkan"
    if name == "updates.check" and value not in ("weekly", "off"):
        return "updates.check must be weekly or off"
    if name == "service.idle_stop" and not TIME_SPAN.match(value):
        return "service.idle_stop must be a time such as 15min, 900s or 1h"
    least = MINIMUM.get(("model", key) if table and table.startswith("models.") else (table, key), 0)
    if isinstance(value, int) and not isinstance(value, bool) and value < least:
        return f"{name} must be at least {least}"
    return None


def parse(text, path=None):
    """The effective settings: the defaults with the file's values applied."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(e.msg, e.lineno, path) from None
    merged = copy.deepcopy(DEFAULTS)
    for key, value in data.items():
        if key == "models":
            merged["models"] = _presets(text, path, value)
            continue
        default = DEFAULTS.get(key)
        if default is None:
            raise ConfigError(f"unknown setting: {key}", line_of(text, key) or line_of(text, None, key), path)
        if isinstance(default, dict):
            if not isinstance(value, dict):
                raise ConfigError(f"{key} must be a table: [{key}]", line_of(text, None, key), path)
            for sub, subvalue in value.items():
                _check(text, path, key, sub, subvalue, default.get(sub))
                merged[key][sub] = subvalue
        else:
            _check(text, path, None, key, value, default)
            merged[key] = value
    if not merged["models"]:
        merged["models"] = copy.deepcopy(BUILTIN)
    elif "model" not in data:
        merged["model"] = next(iter(merged["models"]))
    if merged["model"] not in merged["models"]:
        raise ConfigError(
            f"model = {merged['model']!r} names no [models.{merged['model']}] preset",
            line_of(text, None, "model"),
            path,
        )
    return merged


def _presets(text, path, value):
    if not isinstance(value, dict) or not all(isinstance(v, dict) for v in value.values()):
        raise ConfigError("each model preset must be a table: [models.<id>]", line_of(text, "models"), path)
    for model_id, entry in value.items():
        table = f"models.{model_id}"
        for key, subvalue in entry.items():
            _check(text, path, table, key, subvalue, PRESET.get(key))
        for key in ("file", "engine"):
            if not entry.get(key):
                raise ConfigError(f"{table}.{key} is needed", line_of(text, table), path)
    names = [entry.get("name", model_id) for model_id, entry in value.items()]
    twice = next((name for name in names if names.count(name) > 1), None)
    if twice:
        raise ConfigError(
            f"two presets have the name {twice!r}: clients could not tell them apart", None, path
        )
    return value


def preset(cfg, model_id):
    """The preset with its defaults filled in and its id, or None."""
    entry = cfg["models"].get(model_id)
    return None if entry is None else {**PRESET, "name": model_id, **entry, "id": model_id}


def selected(cfg):
    """The selected preset: the model the service loads and the engine that runs it."""
    return preset(cfg, cfg["model"])


def model_for(cfg, engine):
    """The preset an engine runs outside the service, as in its self-test: the selected preset if it uses
    the engine, else the first preset that does. llama.cpp falls back to the selected model."""
    chosen = selected(cfg)
    if chosen["engine"] == engine:
        return chosen
    found = next((preset(cfg, i) for i in cfg["models"] if preset(cfg, i)["engine"] == engine), None)
    if found or engine == "strata":
        return found
    return {**chosen, "engine": "llama", "context": min(chosen["context"], PRESET["context"])}


def _check(text, path, table, key, value, default):
    name = f"{table}.{key}" if table else key
    if default is None:
        raise ConfigError(f"unknown setting: {name}", line_of(text, table, key), path)
    if key == "cpu_moe_layers" and table and table.startswith("models."):
        if value != "auto" and (isinstance(value, bool) or not isinstance(value, int)):
            raise ConfigError(f'{name} must be "auto" or an integer', line_of(text, table, key), path)
    elif not _same_type(value, default):
        raise ConfigError(f"{name} must be {_type_name(default)}", line_of(text, table, key), path)
    problem = _check_value(table, key, value)
    if problem:
        raise ConfigError(problem, line_of(text, table, key), path)


def load(path=None):
    path = Path(path or paths.CONFIG)
    return parse(path.read_text() if path.exists() else "", path)


def render_value(value):
    if isinstance(value, list):
        return "[" + ", ".join(json.dumps(v) for v in value) + "]"
    return json.dumps(value)


def render(cfg, commented=False):
    """The settings as TOML; commented=True comments out all but the presets, for the starting file."""
    lead = "# " if commented else ""
    lines = []

    def add(table, key, value, note, prefix=lead):
        line = f"{prefix}{key} = {render_value(value)}"
        lines.append(f"{line:40} # {note}" if note else line)

    for key, value in cfg.items():
        if not isinstance(value, dict):
            add(None, key, value, NOTES.get(key), prefix="")
    for key, value in cfg.items():
        if isinstance(value, dict) and key != "models":
            lines += ["", f"[{key}]"]
            for sub, subvalue in value.items():
                add(key, sub, subvalue, NOTES.get((key, sub)))
    for model_id, entry in cfg.get("models", {}).items():
        lines += ["", f"[models.{model_id}]"]
        for sub, subvalue in entry.items():
            add(f"models.{model_id}", sub, subvalue, PRESET_NOTES.get(sub) if commented else None, prefix="")
    return "\n".join(lines) + "\n"


def starting_file():
    return (
        "# lmhost settings. A missing setting uses the default shown.\n"
        "# Remove the leading '# ' from a setting to change it.\n"
        "# `lmhost config show` prints the values in use.\n"
        "# Each [models.<id>] table is a preset; `lmhost model add <file>` writes one.\n\n"
        + render({**DEFAULTS, "models": BUILTIN}, commented=True)
    )


def set_value(text, table, key, value):
    """The file text with one setting changed, keeping everything else; table None is the top level."""
    lines = text.splitlines(keepends=True)
    start, end = (0, None) if table is None else (None, None)
    for i, line in enumerate(lines):
        header = re.match(r"\s*\[\s*([^\]\s]+)\s*\]", line)
        if not header:
            continue
        if start is not None and end is None and i >= start:
            end = i
        if table is not None and header.group(1) == table and start is None:
            start, end = i + 1, None
    setting = f"{key} = {render_value(value)}\n"
    if start is None:
        return text + ("" if text.endswith("\n") or not text else "\n") + f"\n[{table}]\n{setting}"
    section = range(start, len(lines) if end is None else end)
    for pattern in (rf"\s*{re.escape(key)}\s*=", rf"\s*#\s*{re.escape(key)}\s*="):
        for i in section:
            if re.match(pattern, lines[i]):
                lines[i] = setting
                return "".join(lines)
    if start and not lines[start - 1].endswith("\n"):
        lines[start - 1] += "\n"
    lines.insert(start, setting)
    return "".join(lines)


def preset_table(model_id, entry):
    return f"[models.{model_id}]\n" + "".join(f"{k} = {render_value(v)}\n" for k, v in entry.items())


def add_preset(text, model_id, entry):
    """The file text with a preset added; a file without presets keeps the built-in one."""
    tables = [] if tomllib.loads(text).get("models") else list(BUILTIN.items())
    for table in [*tables, (model_id, entry)]:
        text += ("" if text.endswith("\n") or not text else "\n") + "\n" + preset_table(*table)
    return text


def remove_table(text, table):
    """The file text without `table`, from its header to the next header; comments right above the next
    header stay with it."""
    kept, inside, pending = [], False, []
    for line in text.splitlines(keepends=True):
        header = re.match(r"\s*\[\s*([^\]\s]+)\s*\]", line)
        if header:
            inside = header.group(1) == table
            if not inside:
                kept += pending
            pending = []
        if inside:
            if not line.strip() or line.lstrip().startswith("#"):
                pending.append(line)
            else:
                pending = []
        else:
            kept.append(line)
    return re.sub(r"\n{3,}", "\n\n", "".join(kept))


def set_model(text, model_id):
    return set_value(text, None, "model", model_id)


def context(cfg):
    """The context size of the selected model."""
    return selected(cfg)["context"]


def engine_port(cfg):
    return int(cfg["service"]["listen"].rpartition(":")[2]) + 1


def model_file(cfg, model=None):
    return Path((model or selected(cfg))["file"]).expanduser()
