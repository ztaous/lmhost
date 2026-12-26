"""The OpenCode provider entry for the service, made from the settings, and its place in OpenCode's config."""

import json
import os
import tempfile

from . import config, jsonc, paths
from .builds import LlmError

# OpenCode keeps this many tokens of the context free for the answer. Thinking tokens count as output,
# so the model with thinking off needs less, which leaves more room for files.
OUTPUT_TOKENS = {"think": 8192, "nothink": 4096}
KEY = "lmhost"
PATH = ("providers", KEY)
NAME = ".".join(PATH)
RESTART = "run: opencode service restart"


def model_entry(name, label, context, output, extra=None):
    entry = {
        "name": f"{name} ({label})",
        "modelID": name,
        "capabilities": {"tools": True, "input": ["text"], "output": ["text"]},
        "limit": {"context": context, "output": output},
    }
    return {**entry, **(extra or {})}


def entries(name, context, thinking):
    if not thinking:
        return {name: model_entry(name, "local", context, OUTPUT_TOKENS["nothink"])}
    nothink = {"body": {"chat_template_kwargs": {"enable_thinking": False}}}
    return {
        name: model_entry(name, "local", context, OUTPUT_TOKENS["think"]),
        f"{name}-nothink": model_entry(
            name, "local, thinking off", context, OUTPUT_TOKENS["nothink"], nothink
        ),
    }


def models(cfg):
    """An entry for each preset, and one with thinking off for each thinking model."""
    found = {}
    for model_id in cfg["models"]:
        entry = config.preset(cfg, model_id)
        found |= entries(entry["name"], entry["context"], entry["thinking"])
    return found


def entry(cfg):
    """The provider entry that goes under providers.lmhost."""
    return {
        "name": "lmhost",
        "package": "@opencode/ai/providers/openai-compatible",
        "settings": {"baseURL": f"http://{cfg['service']['listen']}/v1"},
        "models": models(cfg),
    }


def provider(cfg):
    """A whole OpenCode config file with only the lmhost provider."""
    return {"$schema": "https://opencode.ai/config.json", "providers": {KEY: entry(cfg)}}


def provider_text(cfg):
    return json.dumps(provider(cfg), indent=2) + "\n"


def copy_hint(file):
    return f"add {NAME} from lmhost opencode to {paths.short(file)}, then {RESTART}"


def files():
    """The global OpenCode config files that exist; OpenCode merges them."""
    found = [paths.OPENCODE / name for name in ("opencode.jsonc", "opencode.json")]
    return [f for f in found if f.exists() or f.is_symlink()]


def link_target(file):
    """Where the config file really is when it or its folder is a link, else None."""
    return file.resolve() if file.is_symlink() or paths.OPENCODE.is_symlink() else None


def text_of(file):
    try:
        return file.read_bytes().decode() if file.exists() else ""
    except (OSError, UnicodeDecodeError) as e:
        raise LlmError(f"cannot read {paths.short(file)}: {e}") from None


def read(file):
    """The lmhost entry in an OpenCode config file, or None."""
    text = text_of(file)
    if not text.strip():
        return None
    try:
        return jsonc.get(jsonc.loads(text), PATH)
    except jsonc.JSONCError as e:
        raise LlmError(f"{paths.short(file)}: {e}") from None


def config_file():
    """The file for the lmhost entry: the one that holds it, else the only regular file, else opencode.json.
    It can be a link, to show where the entry belongs; such a file is never written."""
    present = files()
    regular = [f for f in present if link_target(f) is None]
    holding = [f for f in present if read(f) is not None]
    if len(holding) > 1:
        raise LlmError(f"{NAME} is in both {paths.short(holding[0])} and {holding[1].name}: remove one")
    if holding:
        return holding[0]
    if len(regular) > 1:
        raise LlmError(f"both {paths.short(regular[0])} and {regular[1].name} exist: {copy_hint(regular[0])}")
    if regular:
        return regular[0]
    return present[0] if present else paths.OPENCODE / "opencode.json"


def managed():
    """The config file when it is a regular file that holds the lmhost entry, else None."""
    file = config_file()
    return file if link_target(file) is None and read(file) is not None else None


def write(file, change):
    """Apply `change` to the file text and save it in one step; True when the text changed."""
    target = link_target(file)
    if target is not None:
        raise LlmError(
            f"{paths.short(file)} is a link to {paths.short(target)}, so lmhost does not change it"
        )
    text = text_of(file)
    try:
        new = change(text)
    except jsonc.JSONCError as e:
        raise LlmError(f"{paths.short(file)}: {e}; it is unchanged") from None
    if new == text:
        return False
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=file.parent, prefix=f".{file.name}.")
        try:
            with os.fdopen(fd, "wb") as out:
                if file.exists():
                    os.fchmod(out.fileno(), file.stat().st_mode & 0o777)
                out.write(new.encode())
            os.replace(tmp, file)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    except OSError as e:
        raise LlmError(f"cannot write {paths.short(file)}: {e}") from None
    return True


def install(cfg):
    """Add or update the lmhost entry in the OpenCode config; True when the file changed."""
    value = entry(cfg)
    return write(
        config_file(),
        lambda text: jsonc.set_key(text, PATH, value) if text.strip() else provider_text(cfg),
    )


def remove():
    """Remove the lmhost entry from the OpenCode config; True when the file changed."""
    file = config_file()
    if read(file) is None:
        return False
    return write(file, lambda text: jsonc.remove_key(text, PATH))
