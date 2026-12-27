"""The OpenCode coding suite: each task runs through `opencode run` in a sandbox, then its check runs."""

import contextlib
import hashlib
import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.request
from pathlib import Path

from .. import opencode, paths, results, stats
from ..service import PROXYD

HERE = Path(__file__).resolve().parent
TASKS = HERE / "tasks"
RESULTS = paths.RESULTS / "eval"
LOGS = paths.LOGS / "eval"


def opencode_binary():
    found = shutil.which("opencode")
    if not found:
        raise RuntimeError("opencode is not on PATH")
    return Path(found).resolve()


def inner_bridge(api):
    # bwrap can share the whole host network or none of it. The sandbox gets none, and a Unix socket
    # carries the API port in: systemd-socket-proxyd on each side converts between TCP and the socket.
    return (
        f'systemd-socket-activate -l {api} {PROXYD} "$API_SOCK" >/dev/null 2>&1 & '
        f"for i in $(seq 100); do curl -s -o /dev/null http://{api}/health && break; "
        f"sleep 0.1; done; "
        f'exec "$@"'
    )


HIDDEN = ("/home", "/tmp", "/run", "/var/tmp")


def sandbox(root, check=False, env=None):
    args = [
        "bwrap",
        "--ro-bind",
        "/",
        "/",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        *(arg for folder in HIDDEN for arg in ("--tmpfs", folder)),
    ]
    if check:
        args += ["--ro-bind", str(HERE), str(HERE), "--ro-bind", str(TASKS), str(TASKS)]
    else:
        package = opencode_binary().parents[1]
        args += ["--ro-bind", str(package), str(package)]
    return args + [
        "--bind",
        str(root),
        str(root),
        "--remount-ro",
        "/home",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        *(["--setenv", "PYTHONPATH", str(HERE)] if check else []),
        *[arg for key, value in (env or {}).items() for arg in ("--setenv", key, value)],
        "--setenv",
        "PATH",
        os.environ.get("PATH", "/usr/bin:/bin"),
        "--setenv",
        "LANG",
        os.environ.get("LANG", "C.UTF-8"),
        "--setenv",
        "PYTHONDONTWRITEBYTECODE",
        "1",
        "--setenv",
        "HOME",
        str(root / "home"),
        "--setenv",
        "XDG_CONFIG_HOME",
        str(root / "config"),
        "--setenv",
        "XDG_DATA_HOME",
        str(root / "data"),
        "--setenv",
        "XDG_STATE_HOME",
        str(root / "state"),
        "--setenv",
        "XDG_CACHE_HOME",
        str(root / "cache"),
        "--setenv",
        "TMPDIR",
        str(root / "tmp"),
        "--setenv",
        "API_SOCK",
        str(root / "api.sock"),
        "--chdir",
        str(root / "repo"),
    ]


def with_api(root, api, cmd):
    return [*sandbox(root), "sh", "-c", inner_bridge(api), "sh", *cmd]


@contextlib.contextmanager
def api_bridge(root, api):
    sock = root / "api.sock"
    proc = subprocess.Popen(
        ["systemd-socket-activate", "-l", str(sock), PROXYD, api],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            if sock.exists():
                break
            time.sleep(0.05)
        else:
            raise RuntimeError(f"API bridge socket {sock} did not appear")
        yield
    finally:
        proc.terminate()
        proc.wait()


def make_root():
    root = Path(tempfile.mkdtemp(prefix="opencode-eval-"))
    for sub in ("home", "config/opencode", "data", "state", "cache", "tmp", "repo"):
        (root / sub).mkdir(parents=True)
    return root


def task_dirs(selected=None, tiers=None):
    dirs = sorted(d for d in TASKS.iterdir() if d.is_dir())
    if selected:
        dirs = [d for d in dirs if d.name.split("-")[0] in selected or d.name in selected]
    if tiers:
        dirs = [d for d in dirs if task_info(d)["tier"] in tiers]
    return dirs


def task_info(task):
    return tomllib.loads((task / "task.toml").read_text())


def tree_hash(*paths_):
    digest = hashlib.sha256()
    for root in paths_:
        files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file())
        for path in files:
            if "__pycache__" not in path.parts:
                digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()[:12]


def harness_hash():
    """The code that runs and checks the tasks; with the OpenCode version, it fixes the harness."""
    return tree_hash(HERE / "runner.py", HERE / "checklib.py")


def task_hashes(dirs):
    return {task.name: tree_hash(task) for task in dirs}


def check(task, repo, wrap=()):
    try:
        r = subprocess.run(
            [*wrap, sys.executable, "-s", str(task / "check.py"), str(repo)],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=150,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return False, "check timed out"
    return r.returncode == 0, (r.stdout + r.stderr).strip()[-300:]


def verify(tasks=None):
    """Each task's start state must fail its check and keep its keep-passing tests, and its reference
    solution must pass."""
    bad = 0
    for task in task_dirs(tasks):
        root = make_root()
        keep = bool(task_info(task).get("keep_passing"))
        try:
            shutil.copytree(task / "start", root / "repo", dirs_exist_ok=True)
            start_ok, start_msg = check(task, root / "repo", sandbox(root, check=True))
            keep_ok, keep_msg = True, ""
            if keep:
                only = {"CHECK_ONLY": "keep_passing"}
                keep_ok, keep_msg = check(task, root / "repo", sandbox(root, check=True, env=only))
            shutil.copytree(task / "solution", root / "repo", dirs_exist_ok=True)
            sol_ok, sol_msg = check(task, root / "repo", sandbox(root, check=True))
        finally:
            shutil.rmtree(root)
        good = not start_ok and keep_ok and sol_ok
        bad += not good
        print(
            f"{'ok  ' if good else 'FAIL'} {task.name}: start -> {start_msg or 'pass'}"
            + (f" | keep-passing on start -> {keep_msg or 'pass'}" if keep else "")
            + f" | solution -> {sol_msg or 'pass'}"
        )
    return 1 if bad else 0


def sandbox_test(api):
    root = make_root()
    outside = Path.home() / ".opencode-eval-escape-test"
    listener = socket.create_server(("127.0.0.1", 0))
    script = (
        f"touch {outside} 2>/dev/null && echo 'home write: allowed'; "
        f"touch /etc/escape-test 2>/dev/null && echo 'system write: allowed'; "
        f"touch {root}/repo/inside && echo 'task folder write: ok'; "
        f"test -e {Path.home()}/.config && echo 'home visible'; "
        f"test -e {HERE} && echo 'evals visible'; "
        f"echo network interfaces: $(tail -n +3 /proc/net/dev | cut -d: -f1); "
        f"curl -s -o /dev/null --max-time 3 http://127.0.0.1:{listener.getsockname()[1]}/ "
        f"&& echo 'host localhost port: reachable'; "
        f"curl -sf -o /dev/null http://{api}/health && echo 'local API: ok'"
    )
    try:
        with api_bridge(root, api):
            out = subprocess.run(
                with_api(root, api, ["sh", "-c", script]), capture_output=True, text=True, timeout=300
            )
        print(out.stdout + out.stderr, end="")
        want = ["task folder write: ok", "network interfaces: lo", "local API: ok"]
        good = out.stdout.splitlines() == want and not outside.exists()
    finally:
        listener.close()
        shutil.rmtree(root)
    print("sandbox: ok" if good else "sandbox: FAIL")
    return 0 if good else 1


def git(repo, *args):
    subprocess.run(
        ["git", "-c", "user.name=eval", "-c", "user.email=eval@localhost", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def parse_events(stdout):
    row = {
        "turns": 0,
        "tool_calls": 0,
        "tool_errors": 0,
        "prompt_tokens": 0,
        "new_prompt_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "peak_context": 0,
        "finish": None,
        "answer": "",
    }
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        part = event.get("part", {})
        if event.get("type") == "tool_use":
            row["tool_calls"] += 1
            row["tool_errors"] += part.get("state", {}).get("status") != "completed"
        elif event.get("type") == "text":
            row["answer"] = part.get("text", "")[-500:]
        elif event.get("type") == "step_finish":
            tokens = part.get("tokens", {})
            prompt = tokens.get("input", 0) + tokens.get("cache", {}).get("read", 0)
            row["turns"] += 1
            row["prompt_tokens"] += prompt
            row["new_prompt_tokens"] += tokens.get("input", 0)
            row["output_tokens"] += tokens.get("output", 0)
            row["reasoning_tokens"] += tokens.get("reasoning", 0)
            row["peak_context"] = max(row["peak_context"], prompt + tokens.get("output", 0))
            row["finish"] = part.get("reason")
    return row


def text(stream):
    return stream.decode(errors="replace") if isinstance(stream, bytes) else (stream or "")


def run_task(task, cfg, model, time_limit, log):
    root = make_root()
    repo = root / "repo"
    try:
        shutil.copytree(task / "start", repo, dirs_exist_ok=True)
        git(repo, "init", "-q")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "start")
        (root / "config/opencode/opencode.json").write_text(json.dumps(opencode.provider(cfg), indent=1))
        api = cfg["service"]["listen"]
        cmd = [
            str(opencode_binary()),
            "run",
            "--standalone",
            "--auto",
            "--archived",
            "--format",
            "json",
            "-m",
            model,
            (task / "prompt.md").read_text(),
        ]
        began = time.monotonic()
        with api_bridge(root, api):
            try:
                proc = subprocess.run(
                    with_api(root, api, cmd),
                    capture_output=True,
                    timeout=time_limit,
                    stdin=subprocess.DEVNULL,
                )
                stdout, stderr, code, timed_out = text(proc.stdout), text(proc.stderr), proc.returncode, False
            except subprocess.TimeoutExpired as e:
                stdout, stderr, code, timed_out = text(e.stdout), text(e.stderr), None, True
        seconds = round(time.monotonic() - began, 1)
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(stdout + ("\n--- stderr ---\n" + stderr if stderr else ""))
        try:
            status = subprocess.run(
                [*sandbox(root), "git", "status", "--porcelain", "--untracked-files=all"],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=60,
            )
            changed = len(status.stdout.splitlines()) if status.returncode == 0 else None
        except subprocess.TimeoutExpired:
            changed = None
        passed, message = check(task, repo, sandbox(root, check=True))
        return {
            "passed": passed,
            "check": message,
            "seconds": seconds,
            "exit": code,
            "timed_out": timed_out,
            "files_changed": changed,
            **parse_events(stdout),
        }
    finally:
        shutil.rmtree(root, ignore_errors=True)


def run_suite(
    cfg, label, model, engine, repeat=2, tasks=None, time_limit=900, build=None, model_file=None, tiers=None
):
    stamp = time.strftime("%Y-%m-%d-%H%M%S")
    out = RESULTS / f"{stamp}-{label}.jsonl"
    dirs = task_dirs(tasks, tiers)
    hashes = task_hashes(dirs)
    head = results.manifest(
        cfg, build, model_file, label=label, model=model, time_limit=time_limit, repeat=repeat,
        harness=harness_hash(), task_set=tree_hash(*dirs), tasks=hashes,
    )  # fmt: skip
    with urllib.request.urlopen(f"http://{cfg['service']['listen']}/health", timeout=300):
        pass
    results.start(out, head)
    common = {"label": label, "model": model, "engine": engine, "opencode": head["opencode"]}
    for n in range(1, repeat + 1):
        for task in dirs:
            log = LOGS / out.stem / f"{task.name}-{n}.jsonl"
            row = {"task": task.name, "tier": task_info(task)["tier"], "task_hash": hashes[task.name]}
            row |= {"run": n, **common, **run_task(task, cfg, model, time_limit, log)}
            results.append(out, row)
            print(
                f"{'pass' if row['passed'] else 'FAIL'} {task.name} run {n}: {row['seconds']} s, "
                f"{row['turns']} turns, {row['tool_calls']} tools ({row['tool_errors']} errors), "
                f"{row['output_tokens']} out tokens{'  TIMEOUT' if row['timed_out'] else ''}"
                f"{'' if row['passed'] else '  ' + row['check'][:120]}",
                flush=True,
            )
    return out


def by_task(rows):
    found = {}
    for row in rows:
        found.setdefault(row["task"], []).append(bool(row["passed"]))
    return found


def percent(share):
    return f"{share * 100:.0f} %"


def summary(files):
    """Per result file: the pass rate with its interval, then time, turns and tokens per task."""
    for path in files:
        _, rows = results.read(path)
        tasks = by_task(rows)
        rate = stats.pass_rate(tasks)
        seconds = [r["seconds"] for r in rows]
        every = round(rate["every_trial"] * rate["tasks"])
        print(Path(path).stem)
        print(
            f"  passed {percent(rate['share'])} of {rate['trials']} trials"
            f" (95 % interval {percent(rate['low'])} to {percent(rate['high'])});"
            f" {every} of {rate['tasks']} tasks passed every trial"
        )

        def mean(key):
            return statistics.mean(r[key] for r in rows)

        print(
            f"  per task: median {statistics.median(seconds):.0f} s, {mean('turns'):.1f} turns,"
            f" {mean('output_tokens'):.0f} output and {mean('reasoning_tokens'):.0f} thinking tokens;"
            f" {sum(seconds) / 60:.1f} min in total"
        )
        print(
            f"  tool errors {sum(r['tool_errors'] for r in rows)},"
            f" largest context {max(r['peak_context'] for r in rows)} tokens"
        )
        failed = [
            f"{t.split('-')[0]} ({trials.count(False)} of {len(trials)})"
            for t, trials in tasks.items()
            if not all(trials)
        ]
        print(f"  failed: {', '.join(failed) or 'none'}")
    return 0


def per_task(files):
    """A Markdown table of passed trials per task, one column per file."""
    columns = [by_task(results.rows(path)) for path in files]
    print("| Task | " + " | ".join(Path(p).stem for p in files) + " |")
    print("|---|" + "---|" * len(files))
    for task in sorted({t for column in columns for t in column}):
        cells = [f"{sum(c[task])}/{len(c[task])}" if task in c else "-" for c in columns]
        print(f"| {task} | " + " | ".join(cells) + " |")
    return 0


def compare(a_path, b_path):
    """The paired per-task difference in pass rate, b minus a, with a bootstrap interval."""
    a, b = by_task(results.rows(a_path)), by_task(results.rows(b_path))
    diff = stats.paired(a, b)
    if not diff["tasks"]:
        print("the files have no task in common")
        return 1
    verdict = (
        "b passes more" if diff["low"] > 0 else "a passes more" if diff["high"] < 0 else "no clear difference"
    )
    print(
        f"b minus a: {diff['difference'] * 100:+.0f} points (95 % interval {diff['low'] * 100:+.0f}"
        f" to {diff['high'] * 100:+.0f}) over {diff['tasks']} tasks: {verdict}"
    )
    return 0
