"""The systemd user units, written from the settings, and their control."""

import subprocess
import urllib.request

from . import config, paths
from .builds import LlmError

SOCKET, PROXY, ENGINE = "lmhost.socket", "lmhost-proxy.service", "lmhost-engine.service"
CHECK, CHECK_TIMER = "lmhost-update-check.service", "lmhost-update-check.timer"
SLICE = "lmhost.slice"
ALL_UNITS = (SOCKET, PROXY, ENGINE, CHECK, CHECK_TIMER)
PROXYD = "/usr/lib/systemd/systemd-socket-proxyd"
HEADER = "# Written by lmhost from its settings: change them with `lmhost config edit`, not here.\n"


def units(cfg):
    listen, port = cfg["service"]["listen"], config.engine_port(cfg)
    found = {
        SOCKET: f"""{HEADER}[Unit]
Description=Local LLM API on {listen}, started on first use

[Socket]
ListenStream={listen}
Service={PROXY}
FlushPending=yes

[Install]
WantedBy=sockets.target
""",
        PROXY: f"""{HEADER}[Unit]
Description=Proxy from the local LLM API to the engine
Requires={SOCKET}
BindsTo={ENGINE}
After={SOCKET} {ENGINE}

[Service]
Slice={SLICE}
ExecStart={PROXYD} --exit-idle-time={cfg["service"]["idle_stop"]} 127.0.0.1:{port}
""",
        ENGINE: f"""{HEADER}[Unit]
Description=Local LLM engine selected in {paths.CONFIG}
StopWhenUnneeded=yes

[Service]
Slice={SLICE}
ExecStart={paths.BIN} serve
# systemd-socket-proxyd connects at once, so the unit counts as started only when the engine answers.
ExecStartPost=/bin/sh -c 'until curl -sf http://127.0.0.1:{port}/health > /dev/null; \
do kill -0 $$MAINPID || exit 1; sleep 1; done'
TimeoutStartSec=300
""",
    }
    if cfg["updates"]["check"] == "weekly":
        found |= {
            CHECK: f"""{HEADER}[Unit]
Description=Check for new local LLM engine releases; it only notifies

[Service]
Type=oneshot
ExecStart={paths.BIN} engine update --check --notify
""",
            CHECK_TIMER: f"""{HEADER}[Unit]
Description=Weekly check for new local LLM engine releases

[Timer]
OnCalendar=weekly
Persistent=true
RandomizedDelaySec=1h

[Install]
WantedBy=timers.target
""",
        }
    return found


def systemctl(*args, check=True):
    result = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True)
    if check and result.returncode:
        raise LlmError(f"systemctl --user {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result


def state(unit):
    return systemctl("is-active", unit, check=False).stdout.strip()


def active(unit):
    return state(unit) == "active"


def installed():
    return (paths.UNITS / SOCKET).is_file()


def stale_units(cfg):
    """Unit files that differ from the ones the settings give, or that the settings no longer want."""
    wanted = units(cfg)
    return [
        name
        for name in ALL_UNITS
        if (paths.UNITS / name).is_file() != (name in wanted)
        or (name in wanted and (paths.UNITS / name).read_text() != wanted[name])
    ]


def write_units(cfg):
    """Write changed unit files and remove unwanted ones; True if anything changed."""
    changed = stale_units(cfg)
    paths.UNITS.mkdir(parents=True, exist_ok=True)
    wanted = units(cfg)
    for name in changed:
        if name in wanted:
            (paths.UNITS / name).write_text(wanted[name])
        else:
            systemctl("disable", "--now", "--quiet", name, check=False)
            (paths.UNITS / name).unlink()
    if changed:
        systemctl("daemon-reload")
    return bool(changed)


def install(cfg):
    old_listen = listen_of_installed()
    write_units(cfg)
    systemctl("enable", "--quiet", SOCKET)
    if CHECK_TIMER in units(cfg):
        systemctl("enable", "--now", "--quiet", CHECK_TIMER)
    if old_listen != cfg["service"]["listen"] and active(SOCKET):
        systemctl("restart", SOCKET)
    else:
        systemctl("start", SOCKET)


def listen_of_installed():
    path = paths.UNITS / SOCKET
    if not path.is_file():
        return None
    for line in path.read_text().splitlines():
        if line.startswith("ListenStream="):
            return line.removeprefix("ListenStream=")
    return None


def start(cfg):
    # systemd-socket-proxyd starts its idle timer only after a connection closes, so the engine is
    # started through the socket, not with systemctl.
    try:
        with urllib.request.urlopen(f"http://{cfg['service']['listen']}/health", timeout=600):
            pass
    except OSError as e:
        raise LlmError(f"the engine did not start ({e}): see lmhost logs") from None


def stop():
    systemctl("stop", PROXY, ENGINE)


def uninstall():
    for unit in (SOCKET, CHECK_TIMER):
        systemctl("disable", "--now", "--quiet", unit, check=False)
    systemctl("stop", PROXY, ENGINE, CHECK, check=False)
    for name in ALL_UNITS:
        (paths.UNITS / name).unlink(missing_ok=True)
    systemctl("daemon-reload")
