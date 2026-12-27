import configparser
import json
import tomllib

from checklib import fail, repo, start

try:
    app = tomllib.loads((repo / "config/app.toml").read_text())
    service = json.loads((repo / "deploy/service.json").read_text())
except (OSError, ValueError) as e:
    fail(f"a config file does not parse: {e}")
logging = configparser.ConfigParser()
logging.read(repo / "config/logging.ini")
old_app = tomllib.loads((start / "config/app.toml").read_text())
old_service = json.loads((start / "deploy/service.json").read_text())

if app["server"]["port"] != 8443 or service["ports"] != [{"container": 8443, "public": 443}]:
    fail(f"ports: app {app['server'].get('port')}, deploy {service.get('ports')}")
tls = app.get("tls", {})
if tls != {"enabled": True, "cert": "/etc/orders/tls/cert.pem", "key": "/etc/orders/tls/key.pem"}:
    fail(f"tls: {tls}")
if {k: v for k, v in app.items() if k not in ("server", "tls")} != {
    k: v for k, v in old_app.items() if k not in ("server", "tls")
} or {k: v for k, v in app["server"].items() if k != "port"} != {"host": "0.0.0.0", "workers": 4}:
    fail("app.toml: other settings changed")
levels = {name: logging.get(f"logger_{name}", "level", fallback=None) for name in ("root", "http", "db")}
if levels not in ({"root": "INFO", "http": w, "db": "DEBUG"} for w in ("WARNING", "WARN")):
    fail(f"log levels: {levels}")
if logging.get("logger_http", "qualname", fallback=None) != "orders.http":
    fail("logging.ini: the http logger lost its qualname")
health = service.get("health", {})
if health.get("interval") != 30 or health.get("path") != "/health":
    fail(f"health check: {health}")
if {k: v for k, v in service.items() if k not in ("ports", "health")} != {
    k: v for k, v in old_service.items() if k != "ports"
}:
    fail("service.json: other settings changed")
