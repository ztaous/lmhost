"""The self-test: start a build on a spare port with the API paused, check a chat and a tool call, and
measure its speed. The result is recorded in the build's build-info.json."""

import http.client
import json
import os
import signal
import subprocess
import time
import urllib.request
import uuid
from contextlib import contextmanager, nullcontext
from datetime import datetime

from . import bench, builds, config, doctor, engines, paths, results, service
from .builds import LlmError

START_LIMIT = 300
REQUEST_LIMIT = 300
RUNS = 2


def no_model(engine):
    return f"no preset uses {engine}, so there is no model to test it with: lmhost model add <file> adds one"


def port(cfg):
    return config.engine_port(cfg) + 1


@contextmanager
def api_paused():
    """Stops the service, which frees the GPU memory, and starts the socket again afterwards."""
    was_listening = service.active(service.SOCKET)
    print("the API pauses until the test ends", flush=True)
    service.systemctl("stop", service.SOCKET, service.PROXY, service.ENGINE)
    # Python runs no finally block on SIGTERM or SIGHUP (a closed terminal): turn them into an exit.
    handlers = {sig: signal.signal(sig, stop_on_signal) for sig in (signal.SIGTERM, signal.SIGHUP)}
    try:
        yield
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
        if was_listening:
            service.systemctl("start", service.SOCKET)
            print("the API is back", flush=True)


def stop_on_signal(signum, _frame):
    raise SystemExit(128 + signum)


@contextmanager
def running(cfg, model, build, log):
    if not doctor.port_free("127.0.0.1", port(cfg)):
        raise LlmError(f"port {port(cfg)} for the self-test is in use")
    argv, cwd = engines.launch(cfg, model, build, port(cfg), name="selftest-strata-engine")
    with log.open("w") as out:
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            env={**os.environ, **engines.gpu_env(cfg, build)},
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    try:
        wait_healthy(proc, cfg, log)
        yield f"http://127.0.0.1:{port(cfg)}"
    finally:
        # The Strata server starts the engine binary as a child: signal the whole process group.
        signal_group(proc, signal.SIGTERM)
        try:
            proc.wait(30)
        except subprocess.TimeoutExpired:
            pass
        signal_group(proc, signal.SIGKILL)
        proc.wait()
        deadline = time.monotonic() + 10
        while group_alive(proc):
            if time.monotonic() > deadline:
                print(
                    f"a process of the tested engine (group {proc.pid}) still runs; the next test can fail",
                    flush=True,
                )
                break
            time.sleep(0.2)


def signal_group(proc, sig):
    try:
        os.killpg(proc.pid, sig)
    except ProcessLookupError:
        pass


def group_alive(proc):
    try:
        os.killpg(proc.pid, 0)
    except ProcessLookupError:
        return False
    return True


def wait_healthy(proc, cfg, log):
    deadline = time.monotonic() + START_LIMIT
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise LlmError(
                f"the engine exited with code {proc.returncode} during start: see {paths.short(log)}"
            )
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port(cfg)}/health", timeout=5):
                return
        except OSError:
            time.sleep(1)
    raise LlmError(f"the engine did not answer within {START_LIMIT} s: see {paths.short(log)}")


def ask(url, model, text, max_tokens, tools=None):
    messages = [{"role": "user", "content": f"Request {uuid.uuid4()}.\n{text}"}]
    return bench.request(url, model["name"], messages, max_tokens, REQUEST_LIMIT, tools)


def correctness(url, model):
    chat = ask(url, model, "Reply with the single word: ready", 16)
    tool = ask(url, model, bench.TOOL_ASK, 256, bench.TOOLS)
    return {"chat": "ready" in chat["text"].lower(), "tool_call": bench.good_call(tool)}


def speeds(url, model, runs):
    prompt = bench.filler(4096) + "\n\nSummarize the code above in one sentence."
    gen = [ask(url, model, bench.STORY, 128)["tg_ts"] or 0 for _ in range(runs)]
    pp = [ask(url, model, prompt, 1)["pp_ts"] or 0 for _ in range(runs)]
    return gen, pp


def slots(tested):
    """(build, speed runs) in test order. Two builds alternate, A B B A, one speed run per start, so a
    drift in temperature or system load during the test affects both builds alike."""
    if len(tested) == 1:
        return [(tested[0], RUNS)]
    a, b = tested
    return [(a, 1), (b, 1), (b, 1), (a, 1)]


def run(cfg, engine, build, pause=True):
    """Test a build with its engine's model, record the result in its build-info.json, and return it."""
    return run_builds(cfg, engine, [build], pause)[0]


def run_builds(cfg, engine, tested, pause=True):
    """Test one build, or two builds in alternating starts; record each result in its build-info.json."""
    for build in tested:
        if builds.info(build) is None:
            raise LlmError(f"not a finished build: {build}")
    model = config.model_for(cfg, engine)
    if model is None:
        raise LlmError(no_model(engine))
    paths.LOGS.mkdir(parents=True, exist_ok=True)
    log = paths.LOGS / f"selftest-{engine}.log"
    print(f"testing {engine} {' and '.join(b.name for b in tested)}", flush=True)
    started = time.monotonic()
    found = {build: {"gen_runs": [], "pp_runs": []} for build in tested}
    order = slots(tested)
    head = results.manifest(cfg, None, config.model_file(cfg, model), order=[b.name for b, _ in order])
    with api_paused() if pause else nullcontext():
        for build, runs in order:
            result = found[build]
            if "error" in result:
                continue
            try:
                with running(cfg, model, build, log) as url:
                    ask(url, model, "Say hello.", 8)
                    if "chat" not in result:
                        result |= correctness(url, model)
                    gen, pp = speeds(url, model, runs)
                    result["gen_runs"] += [round(x, 1) for x in gen]
                    result["pp_runs"] += [round(x, 1) for x in pp]
            except (LlmError, OSError, http.client.HTTPException, json.JSONDecodeError) as e:
                result |= {"chat": False, "tool_call": False, "error": str(e)}
    out = []
    for build in tested:
        result = found[build]
        record = builds.info(build)
        result = {
            "time": datetime.now().isoformat(timespec="seconds"),
            "model": config.model_file(cfg, model).name,
            "chat": result.get("chat", False),
            "tool_call": result.get("tool_call", False),
            "gen_tps": max(result["gen_runs"], default=0),
            "pp_tps": max(result["pp_runs"], default=0),
            **result,
        }
        result["passed"] = result["chat"] and result["tool_call"]
        result["manifest"] = head | results.build_fields(build)
        record["selftest"] = result
        builds.write_info(build, record)
        print(f"{build.name}: {describe(result)}")
        out.append(result)
    print(f"tested in {time.monotonic() - started:.0f} s")
    return out


def describe(result):
    if not result:
        return "not tested"
    if "error" in result:
        return f"failed: {result['error']}"
    parts = [
        f"chat {'ok' if result['chat'] else 'wrong'}",
        f"tool call {'ok' if result['tool_call'] else 'wrong'}",
    ]
    parts.append(f"generation {result['gen_tps']} tok/s, prompt {result['pp_tps']} tok/s")
    return ("passed: " if result["passed"] else "failed: ") + ", ".join(parts)
