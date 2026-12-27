"""An OpenAI-compatible chat server with known behavior and speeds, for tests of the measurement code.

It answers the requests of lmhost.bench and lmhost.selftest: a chat reply, a tool call followed by an
answer from the tool result, the code hidden in a needle prompt, and cached-token counts for a
conversation that grows. With `timings`, each stream reports the configured speeds as server timings;
without it, tokens arrive `1 / gen_tps` seconds apart.

Run it as a process: python3 tests/fake_engine.py --port N [--gen-tps X] [--pp-tps Y]
"""

import argparse
import json
import re
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CHARS_PER_TOKEN = 4
CODE = re.compile(r"access code for the vault is (\d{6})")


def tokens(text):
    return max(1, len(text) // CHARS_PER_TOKEN)


def reply(body):
    """The answer text and tool calls for a request body."""
    messages = body["messages"]
    last = messages[-1]
    content = "".join(m.get("content") or "" for m in messages if m["role"] == "user")
    if last["role"] == "tool":
        return f"It is {json.loads(last['content'])['temperature']} degrees and rainy in Paris.", []
    if body.get("tools"):
        call = {"name": "get_weather", "arguments": json.dumps({"city": "Paris", "unit": "celsius"})}
        return "", [call]
    if found := CODE.search(content):
        return found.group(1), []
    if "single word: ready" in last["content"]:
        return "ready", []
    return " ".join(["word"] * body["max_tokens"]), []


class Engine(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, gen_tps, pp_tps, timings):
        super().__init__(("127.0.0.1", port), Handler)
        self.gen_tps, self.pp_tps, self.timings = gen_tps, pp_tps, timings
        self.previous = ""
        self.requests = []


class Handler(BaseHTTPRequestHandler):
    server: Engine

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()
        self.wfile.write(b'{"status": "ok"}')

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(body)
        prompt = json.dumps(body["messages"])
        same = next((i for i, (a, b) in enumerate(zip(prompt, self.server.previous)) if a != b), 0)
        self.server.previous = prompt
        text, calls = reply(body)
        pieces = [w + " " for w in text.split(" ")][: body["max_tokens"]] if text else []
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for i, call in enumerate(calls):
            function = {"name": call["name"], "arguments": call["arguments"]}
            self.send(
                {
                    "choices": [
                        {"delta": {"tool_calls": [{"index": i, "id": f"call_{i}", "function": function}]}}
                    ]
                }
            )
        for piece in pieces:
            if not self.server.timings:
                time.sleep(1 / self.server.gen_tps)
            self.send({"choices": [{"delta": {"content": piece}}]})
        out = max(1, len(pieces) + len(calls))
        usage = {
            "prompt_tokens": tokens(prompt),
            "completion_tokens": out,
            "prompt_tokens_details": {"cached_tokens": same // CHARS_PER_TOKEN},
        }
        final = {"choices": [], "usage": usage}
        if self.server.timings:
            final["timings"] = {
                "prompt_per_second": self.server.pp_tps,
                "predicted_per_second": self.server.gen_tps,
            }
        self.send(final)
        self.wfile.write(b"data: [DONE]\n\n")

    def send(self, chunk):
        self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.flush()


@contextmanager
def serve(gen_tps=40.0, pp_tps=800.0, timings=True, port=0):
    """Run the engine on a thread; yields (url, engine)."""
    engine = Engine(port, gen_tps, pp_tps, timings)
    thread = threading.Thread(target=engine.serve_forever)
    thread.start()
    try:
        yield f"http://127.0.0.1:{engine.server_address[1]}", engine
    finally:
        engine.shutdown()
        engine.server_close()
        thread.join()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--gen-tps", type=float, default=40.0)
    ap.add_argument("--pp-tps", type=float, default=800.0)
    a = ap.parse_args()
    Engine(a.port, a.gen_tps, a.pp_tps, True).serve_forever()
