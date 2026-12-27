"""Local model server for AMD GPUs with an OpenAI-compatible API."""

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from . import (
    builds,
    config,
    doctor,
    engines,
    gguf,
    gpu,
    memory,
    opencode,
    paths,
    selftest,
    service,
    strata,
    updates,
)
from .builds import LlmError
from .config import ConfigError
from .install import install_info

ENGINE_TABLES = ("strata", "llama", "gpu")
GROUPS = {
    "Service": ("status", "start", "stop", "logs"),
    "Models": ("model",),
    "Engines": ("engine",),
    "Setup": ("config", "opencode", "doctor", "uninstall"),
}


def ask(question, default=True):
    if not sys.stdin.isatty():
        return False
    answer = input(f"{question} {'[Y/n]' if default else '[y/N]'} ").strip().lower()
    return answer in ("y", "yes") or (default and not answer)


def engine_running():
    return any(service.state(unit) in ("active", "activating") for unit in (service.ENGINE, service.PROXY))


def apply(old, new):
    stale = service.stale_units(new) if service.installed() else []
    if stale:
        service.install(new)
        print("service updated")
    units_changed = any(name in stale for name in (service.SOCKET, service.PROXY, service.ENGINE))
    engine_changed = (
        old is None
        or config.preset(old, old["model"]) != config.preset(new, new["model"])
        or any(old[k] != new[k] for k in ENGINE_TABLES)
    )
    opencode_hint(old, new)
    if units_changed or engine_changed:
        unload("the model is unloaded; the next request loads it with the new settings")


def edit_config(_args):
    path = paths.CONFIG
    path.parent.mkdir(parents=True, exist_ok=True)
    before = path.read_text() if path.exists() else config.starting_file()
    try:
        old = config.parse(before, path)
    except ConfigError as e:
        print(e, file=sys.stderr)
        old = None
    draft = path.with_name(".config.toml.edit")
    draft.write_text(before)
    editor = shlex.split(os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi")
    try:
        while True:
            subprocess.run([*editor, str(draft)], check=False)
            text = draft.read_text()
            try:
                new = config.parse(text, path)
                break
            except ConfigError as e:
                print(e, file=sys.stderr)
                input("Press Enter to edit again, or Ctrl-C to discard the changes. ")
    except (KeyboardInterrupt, EOFError):
        print("\nchanges discarded", file=sys.stderr)
        return 1
    finally:
        draft.unlink(missing_ok=True)
    if path.exists() and text == before:
        print("no change")
        return 0
    path.write_text(text)
    print(f"saved {path}")
    apply(old, new)
    return 0


def show_config(_args):
    print(config.render(config.load()), end="")
    return 0


def config_path(_args):
    print(paths.CONFIG)
    return 0


def settings_text():
    return paths.CONFIG.read_text() if paths.CONFIG.exists() else config.starting_file()


def save_settings(text):
    new = config.parse(text, paths.CONFIG)
    paths.CONFIG.parent.mkdir(parents=True, exist_ok=True)
    paths.CONFIG.write_text(text)
    return new


def list_models(_args):
    cfg = config.load()
    if not cfg["models"]:
        print(config.NO_PRESET)
        return 0
    rows = [("", "ID", "NAME", "ENGINE", "CONTEXT", "FILE")]
    for model_id in cfg["models"]:
        entry = config.preset(cfg, model_id)
        file = config.model_file(cfg, entry)
        missing = "" if file.is_file() else " (missing)"
        mark = "*" if model_id == cfg["model"] else ""
        rows.append(
            (
                mark,
                model_id,
                entry["name"],
                entry["engine"],
                str(entry["context"]),
                paths.short(file) + missing,
            )
        )
    widths = [max(len(row[i]) for row in rows) for i in range(1, 5)]
    for mark, *cells, file in rows:
        print(f"{mark:1} " + "  ".join(cell.ljust(width) for cell, width in zip(cells, widths)) + "  " + file)
    return 0


def use_model(args):
    old = config.load()
    entry = config.preset(old, args.id)
    if entry is None:
        raise LlmError(f"no preset {args.id}: lmhost model list shows the presets")
    new = save_settings(config.set_model(settings_text(), args.id))
    print(f"selected {args.id}: {entry['name']} on {entry['engine']}, {entry['context']} tokens")
    if not config.model_file(new).is_file():
        print(f"the model file is missing: {paths.short(config.model_file(new))}")
    build = builds.current(entry["engine"])
    if build is None:
        print(f"{entry['engine']} has no build yet: lmhost engine install {entry['engine']}")
    elif entry["engine"] == "strata" and not strata.ready(strata.data_dir(entry, builds.info(build))):
        print(f"the model is not converted for Strata yet: {strata.convert_command(build)}")
    if old["model"] != args.id:
        unload(f"{old['model']} is unloaded; the next request loads {args.id}")
    return 0


def add_model(args):
    file = Path(args.file).expanduser().resolve()
    try:
        meta = gguf.read(file)
    except gguf.GGUFError as e:
        raise LlmError(f"{e}: {file}") from None
    if not meta["complete"]:
        raise LlmError(f"the model file is shorter than its data, download it again: {file}")
    if meta.get("general.type", "model") != "model":
        raise LlmError(f"the file is a {meta['general.type']} file, not a model: {file}")
    name = meta.get("general.name")
    name = name if isinstance(name, str) and name else file.stem
    model_id = args.new_id or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", model_id):
        raise LlmError(f"{model_id!r} cannot be a preset id: use letters, digits, - and _")
    text = settings_text()
    old = config.parse(text, paths.CONFIG)
    if model_id in old["models"]:
        raise LlmError(f"preset {model_id} exists: lmhost config edit changes it, or --id names a new one")
    taken = next((i for i in old["models"] if config.preset(old, i)["name"] == model_id), None)
    if taken:
        raise LlmError(f"preset {taken} already serves the name {model_id}: --id names the new preset")
    arch = meta.get("general.architecture")
    strata_model = (
        arch,
        meta.get(f"{arch}.block_count"),
        meta.get(f"{arch}.expert_count"),
        meta.get("general.file_type"),
    ) == engines.STRATA_GGUF
    engine = args.engine or ("strata" if strata_model else "llama")
    if engine == "strata" and not strata_model:
        raise LlmError("Strata runs only Qwen4-35B-A3B Q4_K_M: use --engine llama")
    default, trained = config.PRESET["context"], gguf.context_length(meta)
    if engine == "strata":
        context = engines.REFERENCE_CONTEXT
    elif trained and trained >= config.MINIMUM[("model", "context")]:
        context = min(default, trained)
    else:
        context = default
    entry = {
        "file": paths.short(file),
        "engine": engine,
        "context": context,
        "thinking": gguf.has_thinking(meta),
        "cpu_moe_layers": engines.REFERENCE_CPU_MOE_LAYERS if strata_model else "auto",
    }
    new = save_settings(config.add_preset(text, model_id, entry))
    chosen = (
        "it is the selected preset" if new["model"] == model_id else f"lmhost model use {model_id} selects it"
    )
    print(f"{config.preset_table(model_id, entry)}\nadded to {paths.short(paths.CONFIG)}; {chosen}")
    opencode_hint(old, new)
    return 0


def remove_model(args):
    old = config.load()
    entry = config.preset(old, args.id)
    if entry is None:
        raise LlmError(f"no preset {args.id}: lmhost model list shows the presets")
    if args.id == old["model"]:
        raise LlmError(f"{args.id} is the selected preset: select another with lmhost model use <id> first")
    text = config.remove_table(settings_text(), f"models.{args.id}")
    if args.id in config.parse(text, paths.CONFIG)["models"]:
        raise LlmError(
            f"could not find the [models.{args.id}] table to remove: lmhost config edit removes it"
        )
    new = save_settings(text)
    print(f"removed the preset {args.id}; the model file stays: {paths.short(config.model_file(old, entry))}")
    converted = strata.model_dir(entry)
    if entry["engine"] == "strata" and converted.is_dir() and config.model_for(new, "strata") is None:
        print(f"its files converted for Strata stay; delete them to free the space: {paths.short(converted)}")
    opencode_hint(old, new)
    return 0


def unload(message):
    if engine_running():
        service.stop()
        print(message)


def opencode_hint(old, new):
    if old is not None and opencode.entry(old) == opencode.entry(new):
        return
    try:
        file = opencode.managed()
        if file is None:
            change = "may have changed" if old is None else "changed"
            print(f"The OpenCode entry {change}: lmhost opencode shows it")
        elif opencode.install(new):
            print(f"updated {opencode.NAME} in {paths.short(file)}; {opencode.RESTART}")
    except LlmError as e:
        print(f"could not update the OpenCode entry: {e}")


def state():
    engine = service.state(service.ENGINE)
    if engine == "active":
        return "running"
    if engine == "activating":
        return "starting"
    if service.active(service.SOCKET):
        return "idle: the next request starts it"
    return "off: the socket is not listening (run ./install.sh in the repo)"


def memory_rows(cfg, model):
    """The share of the model files in RAM and, while the engine runs, its memory use and pressure."""
    rows = []
    build = builds.current(model["engine"])
    files = [f for f in engines.page_cache_files(cfg, model, build) if f.is_file()] if build else []
    if files:
        total = sum(f.stat().st_size for f in files)
        cached = sum(memory.resident_bytes(f) for f in files)
        rows.append(("model RAM", f"{cached / memory.GIB:.1f} of {memory.gib(total)} of model data in RAM"))
    state = memory.slice_state()
    if state:
        pressure = "-" if state["pressure"] is None else f"{state['pressure']:.1f} %"
        rows.append(("memory", f"{memory.gib(state['current'])} in use, pressure {pressure}"))
    return rows


def status(_args):
    cfg = config.load()
    chosen = config.preset(cfg, cfg["model"])
    model = "none: lmhost model add <file> adds a preset"
    if chosen:
        model = f"{chosen['id']}: {chosen['name']} on {chosen['engine']}, {chosen['context']} tokens"
    rows = [("service", state()), ("model", model)]
    for engine in builds.KNOWN_GOOD:
        build = builds.current(engine)
        text = f"{build.name}, commit {builds.info(build)['commit'][:10]}" if build else "no build"
        rows.append((engine, text))
    rows += [
        ("API", f"http://{cfg['service']['listen']}/v1, unloads after {cfg['service']['idle_stop']} idle"),
    ]
    dev = gpu.device()
    if dev:
        used, total = gpu.vram_mib(dev)
        rows.append(("VRAM", f"{used} of {total} MiB in use"))
    rows += memory_rows(cfg, chosen) if chosen else []
    info = install_info()
    tool = paths.short(paths.BIN) + (
        f", from {paths.short(info['repo'])} at {info['commit']}" if info else ""
    )
    rows += [
        ("settings", paths.short(paths.CONFIG) + ("" if paths.CONFIG.exists() else " (absent: defaults)")),
        ("tool", tool),
        ("data", paths.short(paths.DATA)),
        ("models", paths.short(paths.MODELS)),
        ("units", paths.short(paths.UNITS / "lmhost*")),
        ("logs", "lmhost logs; Strata engine: lmhost logs --engine"),
    ]
    for name, value in rows:
        print(f"{name:10} {value}")
    return 0


def start(_args):
    cfg = config.load()
    chosen = config.selected(cfg)
    print(f"loading {chosen['id']} on {chosen['engine']}...", flush=True)
    service.start(cfg)
    print("loaded")
    return 0


def stop(_args):
    service.stop()
    print("unloaded")
    return 0


def logs(args):
    if args.engine:
        log = paths.LOGS / "strata.log"
        cmd = ["tail", "-n", str(args.lines), *(["-F"] if args.follow else []), str(log)]
    else:
        cmd = [
            "journalctl",
            "--user",
            "-u",
            service.ENGINE,
            "-u",
            service.PROXY,
            "-n",
            str(args.lines),
            "--no-pager",
            *(["-f"] if args.follow else []),
        ]
    return subprocess.run(cmd).returncode


def serve(_args):
    engines.serve(config.load())
    return 1


def install_engine(args):
    cfg = config.load()
    ref = args.version or builds.KNOWN_GOOD[args.engine]
    return 0 if updates.install(cfg, args.engine, ref) else 1


def update_engine(args):
    cfg = config.load()
    if args.check:
        if args.rebuild:
            raise LlmError("--check does not take --rebuild")
        newer = updates.check(cfg, [args.engine] if args.engine else list(builds.KNOWN_GOOD))
        if args.notify:
            updates.notify(newer)
        return 0
    if args.rebuild:
        engine = args.engine or config.selected(cfg)["engine"]
        return 0 if updates.update(cfg, engine, rebuild=True) else 1
    held = False
    for engine in [args.engine] if args.engine else list(builds.KNOWN_GOOD):
        if not args.engine and builds.current(engine) is None:
            print(f"{engine}: not installed, skipped (lmhost engine install {engine})")
            continue
        held |= not updates.update(cfg, engine)
    return 1 if held else 0


def rollback_engine(args):
    cfg = config.load()
    old = builds.previous(args.engine)
    if old is None:
        raise LlmError(f"no previous {args.engine} build: lmhost engine list shows the builds")
    builds.switch(args.engine, old)
    print(f"{args.engine}: now using {old.name}")
    model = config.model_for(cfg, "strata")
    if args.engine == "strata" and model and not strata.ready(strata.data_dir(model, builds.info(old))):
        print(f"the model is not converted for this build: {strata.convert_command(old)}")
    chosen = config.preset(cfg, cfg["model"])
    if chosen and args.engine == chosen["engine"]:
        unload("the model is unloaded; the next request loads it on this build")
    return 0


def test_engine(args):
    cfg = config.load()
    engine = args.engine or config.selected(cfg)["engine"]
    build = builds.require_current(engine)
    return 0 if selftest.run(cfg, engine, build)["passed"] else 1


def list_engines(_args):
    rocm = builds.rocm_versions()
    for engine in builds.KNOWN_GOOD:
        print(engine)
        now, before = builds.current(engine), builds.previous(engine)
        for build in builds.finished(engine):
            record = builds.info(build)
            mark = "*" if build == now else " "
            role = "current" if build == now else "previous" if build == before else ""
            print(f" {mark} {build.name:<32} {role:<9} {selftest.describe(record.get('selftest'))}")
            if builds.rocm_changes(record, rocm):
                fix = f"lmhost engine update {engine} --rebuild" if build == now else "do not use it"
                print(f"   ROCm changed since this build: {fix}")
        if not builds.finished(engine):
            print(f"   not installed: lmhost engine install {engine}")
    return 0


def show_opencode(_args):
    cfg = config.load()
    print(opencode.provider_text(cfg), end="")
    if not cfg["models"]:
        print(f"the entry lists no models: {config.NO_PRESET}", file=sys.stderr)
    try:
        file = opencode.config_file()
        if opencode.managed():
            note = f"lmhost keeps {opencode.NAME} in {paths.short(file)} up to date"
        elif opencode.link_target(file) is not None:
            note = opencode.copy_hint(file)
        else:
            note = f"lmhost opencode install adds {opencode.NAME} to {paths.short(file)}"
    except LlmError as e:
        note = str(e)
    print(note, file=sys.stderr)
    return 0


def install_opencode(_args):
    cfg = config.load()
    file = opencode.config_file()
    if opencode.link_target(file) is not None:
        print(opencode.provider_text(cfg), end="")
        print(opencode.copy_hint(file), file=sys.stderr)
    had = opencode.read(file) is not None
    if not opencode.install(cfg):
        print(f"{opencode.NAME} in {paths.short(file)} is up to date")
    elif had:
        print(f"updated {opencode.NAME} in {paths.short(file)}; {opencode.RESTART}")
    else:
        print(f"added {opencode.NAME} to {paths.short(file)}; {opencode.RESTART}")
    if not cfg["models"]:
        print(f"the entry lists no models: {config.NO_PRESET}")
    return 0


def remove_opencode(_args):
    file = opencode.config_file()
    if opencode.remove():
        print(f"removed {opencode.NAME} from {paths.short(file)}; {opencode.RESTART}")
    else:
        print(f"no {opencode.NAME} in {paths.short(file)}")
    return 0


def uninstall(args):
    targets = [paths.BIN, paths.DATA, paths.MODELS] if args.all else [paths.BIN, paths.APP]
    try:
        entry_file = opencode.managed()
    except LlmError as e:
        print(f"the OpenCode entry stays: {e}")
        entry_file = None
    listed = [paths.short(t) for t in targets if t.exists()]
    if entry_file:
        listed.append(f"{opencode.NAME} in {paths.short(entry_file)}")
    print("This removes the service units and:\n" + "\n".join(f"  {item}" for item in listed))
    print(f"It keeps {paths.short(paths.CONFIG)} and the original model files.")
    if not ask("Continue?", default=False):
        print("nothing removed")
        return 1
    service.uninstall()
    if entry_file:
        try:
            opencode.remove()
            print(f"removed {opencode.NAME} from {paths.short(entry_file)}; {opencode.RESTART}")
        except LlmError as e:
            print(f"could not remove the OpenCode entry: {e}")
    for target in targets:
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            target.unlink(missing_ok=True)
    print("removed")
    return 0


def action(sub, name, run, help_text):
    p = sub.add_parser(name, help=help_text, description=help_text.replace("%%", "%"))
    p.set_defaults(run=run)
    return p


def run_doctor(_args):
    return doctor.run()


def parser():
    ap = argparse.ArgumentParser(
        prog="lmhost",
        usage="%(prog)s <command> [<args>]",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="command", required=True, metavar="command", help=argparse.SUPPRESS)
    helps = {}

    def command(name, run, help_text):
        helps[name] = help_text
        p = sub.add_parser(name, description=help_text)
        p.set_defaults(run=run)
        return p

    command("status", status, "Show the selected preset, engine builds, API address, and VRAM and RAM use")
    command("start", start, "Load the selected model now")
    command("stop", stop, "Unload the model and free the GPU")
    lg = command("logs", logs, "Show the service log")
    lg.add_argument("-f", "--follow", action="store_true", help="keep printing new lines")
    lg.add_argument("-n", "--lines", type=int, default=100, help="lines to show (default: 100)")
    lg.add_argument("--engine", action="store_true", help="show the Strata engine's own log")

    m = command("model", list_models, "List, add, remove or select model presets")
    msub = m.add_subparsers(title="actions", metavar="<action>")
    action(msub, "list", list_models, "List the presets; * marks the selected one (default)")
    action(msub, "use", use_model, "Select a preset; the next request loads it on its engine").add_argument(
        "id", help="a preset id from lmhost model list"
    )
    ma = action(msub, "add", add_model, "Write a preset from a GGUF model file")
    ma.add_argument("file", help="the GGUF model file")
    ma.add_argument(
        "--id", dest="new_id", metavar="ID", help="the preset id (default: from the model name in the file)"
    )
    ma.add_argument(
        "--engine", choices=config.ENGINES, help="default: strata for the one model it runs, else llama"
    )
    action(msub, "remove", remove_model, "Delete a preset; the model file stays").add_argument(
        "id", help="a preset id from lmhost model list"
    )

    tested = ", ".join(f"{e} {r}" for e, r in builds.KNOWN_GOOD.items())
    e = command("engine", list_engines, "List, install, update, test or roll back engine builds")
    esub = e.add_subparsers(title="actions", metavar="<action>")
    action(esub, "list", list_engines, "List the builds and their self-test results (default)")
    ei = action(esub, "install", install_engine, "Build a version and use it if it passes the self-test")
    ei.add_argument("engine", choices=builds.KNOWN_GOOD)
    ei.add_argument("--version", metavar="TAG", help=f"a release tag (default: the tested version: {tested})")
    eu = action(
        esub,
        "update",
        update_engine,
        "Build the newest release and use it if it passes the self-test at 90 %% of the current speed",
    )
    eu.add_argument("engine", nargs="?", choices=builds.KNOWN_GOOD, help="default: every installed engine")
    eu.add_argument(
        "--rebuild",
        action="store_true",
        help="rebuild the current version, after a ROCm update or a backend change"
        " (default: the selected preset's engine)",
    )
    eu.add_argument("--check", action="store_true", help="only list newer releases")
    eu.add_argument("--notify", action="store_true", help=argparse.SUPPRESS)
    action(esub, "rollback", rollback_engine, "Go back to the previous build").add_argument(
        "engine", choices=builds.KNOWN_GOOD
    )
    action(
        esub,
        "test",
        test_engine,
        "Self-test the current build: a chat, a tool call and speed (pauses the API)",
    ).add_argument(
        "engine", nargs="?", choices=builds.KNOWN_GOOD, help="default: the selected preset's engine"
    )

    c = command("config", show_config, "Show or edit the settings")
    csub = c.add_subparsers(title="actions", metavar="<action>")
    action(csub, "show", show_config, "Print the settings in use (default)")
    action(
        csub, "edit", edit_config, "Edit the settings; they are checked and applied when the editor closes"
    )
    action(csub, "path", config_path, "Print the settings file path")
    o = command("opencode", show_opencode, "Show, install or remove the OpenCode provider entry")
    osub = o.add_subparsers(title="actions", metavar="<action>")
    action(osub, "show", show_opencode, "Print the entry (default)")
    action(osub, "install", install_opencode, "Add or update the entry in the OpenCode config")
    action(osub, "remove", remove_opencode, "Remove the entry from the OpenCode config")
    command("doctor", run_doctor, "Check the setup and print a fix for each problem")
    command("uninstall", uninstall, "Remove lmhost and its service").add_argument(
        "--all", action="store_true", help="also remove builds, results, logs and converted model files"
    )
    command("serve", serve, "Run the selected model in the foreground (the service runs this)")
    ap.epilog = (
        "\n\n".join(
            f"{group}\n" + "\n".join(f"  {name:<11} {helps[name]}" for name in names)
            for group, names in GROUPS.items()
        )
        + "\n\nRun 'lmhost <command> --help' for details."
    )
    return ap


def guarded(prog, run):
    """Run `run` and turn the expected errors into one line and an exit code."""
    try:
        return run()
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    except (LlmError, RuntimeError, OSError, subprocess.CalledProcessError) as e:
        print(f"{prog}: {e}", file=sys.stderr)
        return 1


def main(argv=None):
    args = parser().parse_args(argv)
    return guarded("lmhost", lambda: args.run(args))
