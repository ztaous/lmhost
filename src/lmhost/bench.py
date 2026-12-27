"""Benchmark a running OpenAI-compatible server (llama-server or Strata) with the same requests.

Usage (from the repo, with PYTHONPATH=src):
  python3 -m lmhost.bench [--full]       the service from the settings, compared with the previous run
  python3 -m lmhost.bench <label> --url <http://host:port> --model <name> --model-file <file> [options]
  python3 -m lmhost.bench --compare <a.jsonl> <b.jsonl>
  python3 -m lmhost.bench --summary <results.jsonl>...

Tests, each repeated --runs times, thinking off, greedy (temperature 0):
  gen     a short question, 128 tokens generated
  pp4096  4,096 prompt tokens, 1 token generated
  depth   about 8 % fewer than --depth prompt tokens (the longer text has fewer tokens per character),
          128 generated
  parity  fixed questions, 64 tokens each (once); --compare prints where two runs' answers differ
  needle  a code hidden at 10 %, 50 % and 90 % of the --depth prompt; "found" says if the answer has it
  tools   a request with two tools, then the tool result; "found" says if the call (name and JSON arguments)
          and the answer from the result are right
  turns   one conversation: a 6,000-token code file, then 6 short questions, each with the earlier
          turns; "cached_tokens" shows how much of each prompt the server reused
One warm-up request runs first, so the model's pages are read from disk before the tests. Its prompt
token count sets the characters per token for the other prompts. It is saved only if it fails.
A failed request, or one with no data for --timeout seconds, is saved as a row with "error" and ends the run.
Each prompt starts with a random line, so neither server can reuse a cached prefix. The prompt text is Python
standard library source, so both servers get the same tokens. Speeds come from the server's own `timings`
when it returns them, else from client times (time to first token and the streamed gaps).
Per request the rows add peak VRAM and GTT, the lowest MemAvailable, and disk reads on the model's partition
by any program. Results: --out-dir/<date>-<hhmmss>-serve-<label>[-hold<N>].jsonl
"""

import argparse
import http.client
import json
import sys
import time
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

from . import builds, config, paths, report, results
from .sysmon import MIB, Sampler, disk_stat, gpu_sysfs, hold_memory

RESULTS = paths.RESULTS / "bench"

PARITY = [
    "What is the capital of Australia? Answer in one sentence.",
    "Write a Python function that returns the n-th Fibonacci number iteratively.",
    "Explain in two sentences why the sky is blue.",
    "List the first ten prime numbers, separated by commas.",
    "Translate into French: 'The library opens at nine in the morning.'",
    "What does the Unix command `grep -rn TODO .` do?",
    "Give a JSON object with keys name and age for a 30-year-old named Ana.",
    "If a train travels 120 km in 1.5 hours, what is its average speed? Show the calculation.",
]
NEEDLE = "\n# The access code for the vault is {code}.\n"
NEEDLE_ASK = "\n\nWhat is the access code for the vault? Answer with the code only."
STORY = "Write a long story about a lighthouse keeper who finds a message in a bottle."
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Current weather for a city.",
            "parameters": {
                "type": "object",
                "required": ["city", "unit"],
                "properties": {
                    "city": {"type": "string"},
                    "unit": {"type": "string", "enum": ["celsius", "fahrenheit"]},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a text file from the project.",
            "parameters": {
                "type": "object",
                "required": ["path"],
                "properties": {"path": {"type": "string"}},
            },
        },
    },
]
TOOL_ASK = "What is the weather in Paris right now, in Celsius? Use a tool."
TOOL_RESULT = '{"temperature": 17, "condition": "light rain"}'
TURNS = [
    "I will ask questions about the code above. First: which modules does the first file import?",
    "Which function is defined first? Answer briefly.",
    "Name one class defined in the code.",
    "Summarize the purpose of the first file in one sentence.",
    "Which file in the code is the longest?",
    "What does the last function in the code do? Answer briefly.",
]


def filler(tokens, chars_per_token=3.3):
    """Python standard library source, in a fixed file order, cut to about `tokens` tokens."""
    want = int(tokens * chars_per_token)
    parts, size = [], 0
    for path in sorted(Path(json.__file__).parent.parent.glob("*.py")):
        text = path.read_text(errors="replace")
        parts.append(text)
        size += len(text)
        if size >= want:
            break
    return "".join(parts)[:want]


def needle(text, pos):
    code = f"{uuid.uuid4().int % 10**6:06d}"
    cut = text.rfind("\n", 0, int(len(text) * pos))
    return text[:cut] + NEEDLE.format(code=code) + text[cut:] + NEEDLE_ASK, code


def request(url, model, messages, max_tokens, timeout, tools=None):
    body = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0,
        "top_k": 1,
        "stream": True,
        "stream_options": {"include_usage": True},
        "chat_template_kwargs": {"enable_thinking": False},
    }
    if tools:
        body["tools"] = tools
    req = urllib.request.Request(
        url + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    start = time.monotonic()
    first = last = None
    text, calls, usage, timings, pieces = [], {}, {}, {}, 0
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            line = raw.decode().strip()
            if not line.startswith("data:") or line == "data: [DONE]":
                continue
            chunk = json.loads(line[5:])
            usage = chunk.get("usage") or usage
            timings = chunk.get("timings") or timings
            for choice in chunk.get("choices", []):
                delta = choice.get("delta", {})
                piece = delta.get("content") or ""
                for call in delta.get("tool_calls") or []:
                    slot = calls.setdefault(call.get("index", 0), {"id": None, "name": "", "arguments": ""})
                    slot["id"] = call.get("id") or slot["id"]
                    slot["name"] += call.get("function", {}).get("name") or ""
                    slot["arguments"] += call.get("function", {}).get("arguments") or ""
                if piece or delta.get("tool_calls"):
                    now = time.monotonic()
                    first = first or now
                    last = now
                    pieces += 1
                    text.append(piece)
    end = time.monotonic()
    out_tokens = usage.get("completion_tokens") or pieces
    prompt_tokens = usage.get("prompt_tokens") or timings.get("prompt_n")
    ttft = (first or end) - start
    client_tg = (out_tokens - 1) / (last - first) if first and last and last > first else None
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
    cached = timings.get("cache_n") if cached is None else cached
    return {
        "text": "".join(text),
        "tool_calls": [calls[i] for i in sorted(calls)],
        "prompt_tokens": prompt_tokens,
        "cached_tokens": cached,
        "completion_tokens": out_tokens,
        "ttft_s": round(ttft, 3),
        "total_s": round(end - start, 3),
        "pp_ts": timings.get("prompt_per_second") or (prompt_tokens / ttft if prompt_tokens else None),
        "tg_ts": timings.get("predicted_per_second") or client_tg,
        "speed_source": "server" if timings else "client",
    }


def good_call(row):
    calls = row["tool_calls"]
    if len(calls) != 1 or calls[0]["name"] != "get_weather":
        return False
    try:
        args = json.loads(calls[0]["arguments"])
    except ValueError:
        return False
    return "paris" in str(args.get("city", "")).lower() and args.get("unit") == "celsius"


def compare(a_path, b_path):
    def answers(path):
        return {r["prompt"]: r["text"] for r in results.rows(path) if r["test"] == "parity" and "text" in r}

    a, b = answers(a_path), answers(b_path)
    both = [p for p in PARITY if p in a and p in b]
    same = 0
    for prompt in both:
        x, y = a[prompt], b[prompt]
        common = next((i for i, (p, q) in enumerate(zip(x, y)) if p != q), min(len(x), len(y)))
        same += x == y
        print(f"{'same' if x == y else f'differs at char {common}':>20}  {prompt[:60]}")
        if x != y:
            print(f"{'':>20}  a: {x[common : common + 60]!r}\n{'':>20}  b: {y[common : common + 60]!r}")
    print(f"{same}/{len(both)} answers identical")


def summary(files):
    groups = {}
    for path in files:
        for r in results.rows(path):
            if "label" in r and r["test"] != "parity" and "error" not in r:
                groups.setdefault((r["label"], r.get("hold_gib", 0), r["test"]), []).append(r)
    print(
        "| label | hold GiB | test | prompt tokens | prompt tok/s | generation tok/s | lowest free MiB"
        " | disk read MiB | found |"
    )
    print("|---|---|---|---|---|---|---|---|---|")
    for (label, hold, test), rows in sorted(groups.items()):

        def span(key):
            vals = sorted(r[key] for r in rows if r.get(key) is not None)
            return f"{vals[0]:.0f}-{vals[-1]:.0f}" if vals else "-"

        tg = "-" if test in ("pp4096", "needle") else span("tg_ts")
        found = f"{sum(r['found'] for r in rows)}/{len(rows)}" if "found" in rows[0] else "-"
        print(
            f"| {label} | {hold} | {test} | {span('prompt_tokens')} | {span('pp_ts')} | {tg}"
            f" | {min(r['min_avail_mib'] for r in rows)} | {span('disk_read_mib')} | {found} |"
        )


QUICK_TESTS, FULL_TESTS = "gen,pp4096,tools,turns", "parity,needle,gen,pp4096,depth,tools,turns"


def service_args(cfg, label, full):
    """Arguments for a run against the service, with the model, context and address from the settings."""
    return (
        [label, "--url", f"http://{cfg['service']['listen']}", "--model", config.selected(cfg)["name"]]
        + ["--model-file", str(config.model_file(cfg)), "--depth", str(config.context(cfg))]
        + ["--tests", FULL_TESTS if full else QUICK_TESTS, "--runs", "3" if full else "2"]
    )


def service_run(full):
    cfg = config.load()
    chosen = config.selected(cfg)
    engine, name = chosen["engine"], chosen["name"]
    pattern = f"*-serve-{engine}-{name}-*.jsonl"
    previous = builds.latest(RESULTS.glob(pattern))
    build = builds.require_current(engine)
    code = main(service_args(cfg, f"{engine}-{name}-{build.name}", full) + ["--build", str(build)], cfg)
    if code:
        return code
    print("\nthis run" + (f", against {previous.name}:" if previous else ":"))
    rows = results.rows(builds.latest(RESULTS.glob(pattern)))
    print("\n".join(report.terminal(rows, results.rows(previous) if previous else None)))
    return 0


def main(argv=None, cfg=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("label", nargs="?", help="without a label: test the service from the settings")
    ap.add_argument("--full", action="store_true", help="service run: all tests, 3 runs each")
    ap.add_argument("--url", default="http://127.0.0.1:8080")
    ap.add_argument("--model", help="model name sent in each request")
    ap.add_argument("--model-file", type=Path, help="model file, for disk reads on its partition")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--depth", type=int, default=32768)
    ap.add_argument("--tests", default="parity,needle,gen,pp4096,depth")
    ap.add_argument("--timeout", type=int, default=3600, help="seconds without data before a request fails")
    ap.add_argument(
        "--hold-gib",
        type=int,
        default=0,
        help="hold this much RAM during the run to model desktop memory use",
    )
    ap.add_argument("--build", type=Path, help="engine build folder, recorded in the manifest")
    ap.add_argument("--variant", help="study variant, recorded in each row")
    ap.add_argument("--block", type=int, help="study block, recorded in each row")
    ap.add_argument("--out-dir", type=Path, default=RESULTS)
    ap.add_argument("--compare", nargs=2, metavar="JSONL")
    ap.add_argument("--summary", nargs="+", metavar="JSONL")
    a = ap.parse_args(argv)
    if a.compare:
        return compare(*a.compare)
    if a.summary:
        return summary(a.summary)
    if not a.label:
        return service_run(a.full)
    if not (a.model and a.model_file):
        ap.error("--model and --model-file are required with a label")

    gpu, stat = gpu_sysfs(), disk_stat(a.model_file)
    total_vram = int((gpu / "mem_info_vram_total").read_text())
    if a.variant:
        name = f"{datetime.now():%F-%H%M%S}-{a.variant}-b{a.block}"
    else:
        name = f"{datetime.now():%F-%H%M%S}-serve-{a.label}" + (f"-hold{a.hold_gib}" if a.hold_gib else "")
    study = {"variant": a.variant, "block": a.block} if a.variant else {}
    a.out_dir.mkdir(parents=True, exist_ok=True)
    out = a.out_dir / f"{name}.jsonl"
    held = hold_memory(a.hold_gib) if a.hold_gib else None
    results.start(
        out, results.manifest(cfg, a.build, a.model_file, label=a.label, url=a.url, model=a.model, **study)
    )

    def run(test, n, key, messages, max_tokens, check=None, save=True, tools=None):
        if isinstance(messages, str):
            messages = [{"role": "user", "content": messages}]
        with Sampler(gpu, stat) as s:
            try:
                r = request(a.url, a.model, messages, max_tokens, a.timeout, tools)
            except (OSError, http.client.HTTPException) as e:
                r = {"error": repr(e)}
        row = {
            "label": a.label,
            "test": test,
            "run": n,
            "prompt": key,
            **r,
            "peak_vram_mib": s.vram // MIB,
            "vram_total_mib": total_vram // MIB,
            "peak_gtt_mib": s.gtt // MIB,
            "min_avail_mib": s.min_avail // MIB,
            "disk_read_mib": round(s.read_mib),
            "hold_gib": a.hold_gib,
            **study,
        }
        if check and "error" not in row:
            row["found"] = check(row)
        if save or "error" in row:
            results.append(out, {k: v for k, v in row.items() if k != "text" or test in ("parity", "tools")})
        if "error" in row:
            print(
                f"{test} run {n}: {row['error']}  avail {row['min_avail_mib']} MiB"
                f"  disk {row['disk_read_mib']} MiB\nsaved {out}",
                flush=True,
            )
            return None
        speeds = "  ".join(f"{k} {row[k]:.1f}" for k in ("pp_ts", "tg_ts") if row.get(k))
        print(
            f"{test} run {n} {key or ''}: prompt {row['prompt_tokens']} cached {row['cached_tokens']}"
            f"  {speeds}  ttft {row['ttft_s']} s"
            f"  VRAM {row['peak_vram_mib']} MiB  avail {row['min_avail_mib']} MiB"
            f"  disk {row['disk_read_mib']} MiB",
            flush=True,
        )
        return row

    warm_text = f"Request {uuid.uuid4()}.\n" + filler(4096)
    warm = run("warmup", 1, None, warm_text, 16, save=False)
    if warm is None:
        return 1
    cpt = len(warm_text) / warm["prompt_tokens"]
    depth_text = filler(a.depth, cpt)
    jobs = {
        "parity": [(p, p, 64, 1) for p in PARITY],
        "needle": [(needle(depth_text, pos), f"{pos:.0%}", 16, 1) for pos in (0.1, 0.5, 0.9)],
        "gen": [(STORY, None, 128, a.runs)],
        "pp4096": [(filler(4096, cpt) + "\n\nSummarize the code above in one sentence.", None, 1, a.runs)],
        "depth": [(depth_text + "\n\n" + STORY, None, 128, a.runs)],
    }

    def tools(n):
        messages = [{"role": "user", "content": f"Request {uuid.uuid4()}.\n{TOOL_ASK}"}]
        row = run("tools", n, "call", messages, 256, tools=TOOLS, check=good_call)
        if row is None or not row["found"]:
            return row
        call = row["tool_calls"][0]
        messages += [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": call["id"] or "call_1",
                        "type": "function",
                        "function": {"name": call["name"], "arguments": call["arguments"]},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": call["id"] or "call_1", "content": TOOL_RESULT},
        ]
        return run("tools", n, "answer", messages, 128, tools=TOOLS, check=lambda r: "17" in r["text"])

    def turns(n):
        first = f"Request {uuid.uuid4()}.\n{filler(6000, cpt)}\n\n{TURNS[0]}"
        messages = [{"role": "user", "content": first}]
        for i in range(len(TURNS)):
            if i:
                messages.append({"role": "user", "content": TURNS[i]})
            row = run("turns", n, f"turn {i + 1}", messages, 64)
            if row is None:
                return None
            messages.append({"role": "assistant", "content": row["text"]})
        return row

    for test in a.tests.split(","):
        if test in ("tools", "turns"):
            for n in range(1, a.runs + 1):
                if (tools if test == "tools" else turns)(n) is None:
                    return 1
            continue
        for prompt, key, max_tokens, runs in jobs[test]:
            for n in range(1, runs + 1):
                body, code = prompt if test == "needle" else (prompt, None)
                text = body if test == "parity" else f"Request {uuid.uuid4()}.\n{body}"
                check = (lambda r, c=code: c in r["text"]) if code else None
                if run(test, n, key, text, max_tokens, check) is None:
                    return 1
    del held
    print(f"saved {out}")


if __name__ == "__main__":
    from .cli import guarded

    sys.exit(guarded("bench", main))
