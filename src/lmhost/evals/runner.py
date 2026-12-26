"""The OpenCode coding suite: each task runs through `opencode run` in a sandbox, then its check runs."""

import contextlib
import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from .. import opencode, paths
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


def sandbox(root, check=False):
    args = [
        "bwrap",
        "--ro-bind",
        "/",
        "/",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/home",
        "--tmpfs",
        "/tmp",
        "--tmpfs",
        "/run",
        "--tmpfs",
        "/var/tmp",
    ]
    if check:
        args += ["--ro-bind", str(HERE), str(HERE)]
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


def task_dirs(selected):
    dirs = sorted(d for d in TASKS.iterdir() if d.is_dir())
    if selected:
        dirs = [d for d in dirs if d.name.split("-")[0] in selected or d.name in selected]
    return dirs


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
    bad = 0
    for task in task_dirs(tasks):
        root = make_root()
        try:
            shutil.copytree(task / "start", root / "repo", dirs_exist_ok=True)
            start_ok, start_msg = check(task, root / "repo", sandbox(root, check=True))
            shutil.copytree(task / "solution", root / "repo", dirs_exist_ok=True)
            sol_ok, sol_msg = check(task, root / "repo", sandbox(root, check=True))
        finally:
            shutil.rmtree(root)
        good = not start_ok and sol_ok
        bad += not good
        print(
            f"{'ok  ' if good else 'FAIL'} {task.name}: start -> {start_msg or 'pass'}"
            f" | solution -> {sol_msg or 'pass'}"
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


def run_suite(cfg, label, model, engine, repeat=1, tasks=None, time_limit=900):
    stamp = time.strftime("%Y-%m-%d-%H%M%S")
    out = RESULTS / f"{stamp}-{label}.jsonl"
    RESULTS.mkdir(parents=True, exist_ok=True)
    version = json.loads((opencode_binary().parents[1] / "package.json").read_text())["version"]
    common = {"label": label, "model": model, "engine": engine, "opencode": version}
    with urllib.request.urlopen(f"http://{cfg['service']['listen']}/health", timeout=300):
        pass
    for n in range(1, repeat + 1):
        for task in task_dirs(tasks):
            log = LOGS / out.stem / f"{task.name}-{n}.jsonl"
            row = {"task": task.name, "run": n, **common, **run_task(task, cfg, model, time_limit, log)}
            with out.open("a") as f:
                f.write(json.dumps(row) + "\n")
            print(
                f"{'pass' if row['passed'] else 'FAIL'} {task.name} run {n}: {row['seconds']} s, "
                f"{row['turns']} turns, {row['tool_calls']} tools ({row['tool_errors']} errors), "
                f"{row['output_tokens']} out tokens{'  TIMEOUT' if row['timed_out'] else ''}"
                f"{'' if row['passed'] else '  ' + row['check'][:120]}",
                flush=True,
            )
    return out


def summary(files):
    print(
        f"{'file':44} {'pass':>7} {'median s':>9} {'total min':>10} {'turns':>6} {'tool err':>9} "
        f"{'out tok':>8} {'think tok':>10} {'peak ctx':>9}"
    )
    for path in files:
        rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
        failed = sorted({r["task"].split("-")[0] for r in rows if not r["passed"]})
        seconds = [r["seconds"] for r in rows]
        print(
            f"{Path(path).stem[:44]:44} {sum(r['passed'] for r in rows):>3}/{len(rows):<3} "
            f"{statistics.median(seconds):>9.0f} {sum(seconds) / 60:>10.1f} "
            f"{statistics.mean(r['turns'] for r in rows):>6.1f} {sum(r['tool_errors'] for r in rows):>9} "
            f"{statistics.mean(r['output_tokens'] for r in rows):>8.0f} "
            f"{statistics.mean(r['reasoning_tokens'] for r in rows):>10.0f} "
            f"{max(r['peak_context'] for r in rows):>9}  failed: {','.join(failed) or '-'}"
        )
    return 0
