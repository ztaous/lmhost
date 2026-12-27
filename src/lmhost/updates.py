"""Updates: find new releases, build them beside the current build, and switch only after the self-test."""

import shutil
import subprocess

from . import builds, config, paths, releases, selftest, strata
from .builds import LlmError

SPEED_SHARE = 0.9


def pin(cfg, engine):
    return cfg["updates"][f"pin_{engine}"]


def check(cfg, engines):
    """One line per engine about its newest release; returns "engine tag" for each newer release."""
    newer = []
    for engine in engines:
        have = current_ref(engine)
        if pin(cfg, engine):
            print(f"{engine:<7} pinned (updates.pin_{engine}): lmhost engine update skips it")
            continue
        try:
            newest = releases.latest(engine)
        except LlmError as e:
            print(f"{engine:<7} {e}")
            continue
        back = rolled_back_from(engine)
        if have is None:
            print(
                f"{engine:<7} not installed; the newest release is {newest} (lmhost engine install {engine})"
            )
        elif back and builds.info(back)["ref"] == newest:
            print(
                f"{engine:<7} {newest} was rolled back; "
                f"to use it again: {builds.install_command(engine, newest)}"
            )
        elif releases.is_newer(engine, newest, have):
            print(f"{engine:<7} {have} → {newest} available (lmhost engine update {engine})")
            newer.append(f"{engine} {newest}")
        else:
            print(f"{engine:<7} {have} is the newest release")
    return newer


def notify(newer):
    if not newer:
        return
    if not shutil.which("notify-send"):
        print("notify-send is not installed, so no desktop notice is shown (dnf install libnotify)")
        return
    body = f"New releases: {', '.join(newer)}. lmhost engine update builds and tests them."
    subprocess.run(["notify-send", "--app-name=lmhost", "Local LLM updates", body], check=False)


def rolled_back_from(engine):
    """The previous build when it is newer than the current one, as after lmhost engine rollback."""
    back, have = builds.previous(engine), current_ref(engine)
    return back if back and have and releases.is_newer(engine, builds.info(back)["ref"], have) else None


def current_ref(engine):
    build = builds.current(engine)
    return builds.info(build)["ref"] if build else None


def decide(new, old):
    """Whether a tested build may replace the current one, and why."""
    if not new["passed"]:
        return False, selftest.describe(new)
    if not old:
        return True, "it passed the self-test"
    if not old["passed"]:
        return True, "it passed the self-test; the current build did not"
    for key, name in (("gen_tps", "generation"), ("pp_tps", "prompt")):
        if new[key] < SPEED_SHARE * old[key]:
            share = f"{SPEED_SHARE:.0%}"
            return False, f"{name} speed {new[key]} tok/s is below {share} of the current {old[key]} tok/s"
    speeds = f"generation {new['gen_tps']} tok/s (was {old['gen_tps']})"
    return True, f"{speeds}, prompt {new['pp_tps']} tok/s (was {old['pp_tps']})"


def install(cfg, engine, ref):
    """Build `ref` beside the current build, or reuse a build of it, and make it current if it passes the
    self-test. Returns False when it does not pass."""
    if config.model_for(cfg, engine) is None:
        raise LlmError(selftest.no_model(engine))
    now = builds.current(engine)
    keep = now and current_ref(engine) == ref and same_backend(cfg, engine, now)
    build = now if keep else built(cfg, engine, ref, now)
    return try_build(cfg, engine, build or new_build(cfg, engine, ref), now, compare=False)


def update(cfg, engine, rebuild=False):
    """Build the newest release, or the current version again, beside the current build, and make it current
    if it passes the self-test at no less than SPEED_SHARE of the current speed.
    A build of the release from an earlier run is tested again, not built again.
    Returns False when the new build is held back."""
    if config.model_for(cfg, engine) is None:
        print(f"{engine}: no preset uses it, skipped")
        return True
    now = builds.current(engine)
    have = current_ref(engine)
    if rebuild:
        if now is None:
            raise LlmError(f"{engine} is not installed: lmhost engine install {engine}")
        return try_build(cfg, engine, new_build(cfg, engine, have), now, same_backend(cfg, engine, now))
    if pin(cfg, engine):
        print(f"{engine}: pinned (updates.pin_{engine}), skipped")
        return True
    ref = releases.latest(engine)
    if have and not releases.is_newer(engine, ref, have):
        print(f"{engine}: {have} is the newest release")
        return True
    back = rolled_back_from(engine)
    if back and builds.info(back)["ref"] == ref:
        print(
            f"{engine}: {back.name} was rolled back; to use it again: {builds.install_command(engine, ref)}"
        )
        return True
    build = built(cfg, engine, ref, now) or new_build(cfg, engine, ref)
    return try_build(cfg, engine, build, now, compare=not now or same_backend(cfg, engine, now))


def same_backend(cfg, engine, build):
    """True when `build` uses the GPU backend that the settings ask for. A build of another backend is not
    compared for speed with the new one: the settings chose the backend."""
    wanted = cfg["llama"]["backend"] if engine == "llama" else "rocm"
    return builds.backend(builds.info(build)) == wanted


def new_build(cfg, engine, ref):
    print(f"{engine}: building {ref}; the service keeps working during the build", flush=True)
    return builds.BUILDERS[engine](cfg, ref)[0]


def try_build(cfg, engine, build, now, compare):
    """Convert the model for a Strata build, self-test it, and make it current if it passes; with `compare`
    the current build is tested too and the new one must keep its speed."""
    if engine == "strata":
        strata.prepare(cfg, build)
    with selftest.api_paused():
        if compare and now:
            old, new = selftest.run_builds(cfg, engine, [now, build], pause=False)
        else:
            old, new = None, selftest.run(cfg, engine, build, pause=False)
    ok, reason = decide(new, old)
    ref = builds.info(build)["ref"]
    if build == now:
        print(f"{engine}: {build.name} stays current: {reason}")
    elif ok:
        builds.switch(engine, build)
        print(f"{engine}: now using {build.name}: {reason}")
        if now:
            print(f"lmhost engine rollback {engine} goes back to {now.name}")
    else:
        print(f"{engine}: {build.name} is held back: {reason}")
        if new["passed"]:
            print(f"to use it anyway: {builds.install_command(engine, ref)}")
    prune(cfg, engine, also=build)
    return ok


def built(cfg, engine, ref, now):
    """A build of `ref` that is not current, such as one that an earlier update held back.
    A build of another backend, or a ROCm build made before a ROCm update or for another GPU target,
    is not reused."""
    rocm, target = builds.rocm_versions(), cfg["gpu"]["build_target"]

    def reusable(build):
        record = builds.info(build)
        if record["ref"] != ref or not same_backend(cfg, engine, build):
            return False
        return builds.backend(record) != "rocm" or (
            record.get("gpu_target") == target and not builds.rocm_changes(record, rocm)
        )

    return next((b for b in builds.finished(engine) if b != now and reusable(b)), None)


def prune(cfg, engine, also=None):
    for build in builds.prune(engine, cfg["updates"]["keep_builds"], also):
        print(f"removed the old build {build.name}")
    if engine == "strata":
        kept = {builds.info(b)["conversion"] for b in builds.finished("strata")}
        for data in strata.prune(kept):
            print(f"removed converted model files that no build uses: {paths.short(data)}")
