"""A stand-in VM for live-egress.sh: iptables, iptables-restore, ip6tables, docker, systemctl,
conntrack and `ip link`, with their state in one JSON file. The scripts run unchanged under
CIVISCOPE_HOST_ROOT, with these first in PATH.

Only what the scripts use is here, close to how the real tools behave where it matters: a
restore is all or nothing and empties the chains it declares, systemctl starts from what the
last daemon-reload loaded and runs every ExecStartPre (a leading "-" ignores a failure), the
worker's container goes away with `docker stop`, and killing it under an active unit makes
systemd start it again (Restart=always), through the same ExecStartPre lines.

FAKE_HOST_FAIL names a JSON list of injected failures, each {"cmd": prefix, "mode": ...,
"skip": n, "times": m}: the n first matching calls go through, then the next m (all, without
"times")
* "fail": exits 1 and changes nothing;
* "empty" (docker): exits 0 and prints nothing, as a daemon that lost track would;
* "garbage" (docker): exits 0 and prints something that isn't an answer;
* "orphan" (systemctl stop of the worker): the unit stops, its container keeps running, as
  when ExecStop fails and systemd kills only the `docker run` client.

A container may carry a "state" other than running (paused, restarting), and "ghost_ports"
adds ports on the worker bridge that Docker doesn't list: what the kernel sees, `ip` shows. A
running worker container has a process under <root>/proc, as on the VM.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

WORKER = "civiscope-citizen-worker"
BUILTIN = ("INPUT", "FORWARD", "OUTPUT", "DOCKER-USER")


def state_path() -> Path:
    return Path(os.environ["FAKE_HOST_STATE"])


def load() -> dict:
    return json.loads(state_path().read_text())


def save(state: dict) -> None:
    path = state_path()
    tmp = path.with_name(f"{path.name}.{os.getpid()}")
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(path)


@contextmanager
def locked():
    """The state, read and written back under a lock. Pipelines run two fakes at once, so
    every change goes through here, and nothing runs another fake while holding it."""
    with open(state_path().with_name("state.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = load()
        yield state
        save(state)


def root() -> Path:
    return Path(os.environ["CIVISCOPE_HOST_ROOT"])


def injected(command: str) -> str | None:
    """The failure mode for this call, if one is injected, counting the calls."""
    path = os.environ.get("FAKE_HOST_FAIL")
    if not path or not Path(path).exists():
        return None
    rules = json.loads(Path(path).read_text())
    mode = None
    for rule in rules:
        if command == rule["cmd"] or command.startswith(rule["cmd"] + " "):
            rule["seen"] = rule.get("seen", 0) + 1
            after = rule["seen"] - rule.get("skip", 0)
            if after > 0 and after <= rule.get("times", after) and mode is None:
                mode = rule["mode"]
    Path(path).write_text(json.dumps(rules))
    return mode


def log(state: dict, command: str) -> None:
    state.setdefault("log", []).append(command)


# iptables


def table(state: dict, family: str) -> dict:
    return state.setdefault(family, {name: [] for name in BUILTIN})


def rule_text(words: list[str]) -> str:
    return " ".join(words)


def iptables(family: str, args: list[str]) -> int:
    args = [a for a in args if a != "-w"]
    command = f"{family} {' '.join(args)}"
    with locked() as state:
        log(state, command)
        if injected(command) == "fail":
            return 1
        return run_iptables(table(state, family), args)


def missing(chain: str) -> int:
    print(f"iptables: No chain/target/match by that name ({chain}).", file=sys.stderr)
    return 1


def run_iptables(chains: dict, args: list[str]) -> int:
    if not args:
        return 2
    flag, rest = args[0], args[1:]
    if flag == "-S":
        names = rest[:1] or list(chains)
        for name in names:
            if name not in chains:
                return missing(name)
            print(f"-P {name} ACCEPT" if name in BUILTIN else f"-N {name}")
            for rule in chains[name]:
                print(f"-A {name} {rule}")
        return 0
    if flag == "-L":
        name = rest[0]
        if name not in chains:
            return missing(name)
        print(f"Chain {name} (1 references)")
        print("    pkts      bytes target     prot opt in     out     source     destination")
        for rule in chains[name]:
            print(f"       0        0 {rule}")
        return 0
    name = rest[0] if rest else ""
    if flag == "-N":
        if name in chains:
            return 1
        chains[name] = []
        return 0
    if name not in chains:
        return missing(name)
    spec = rest[1:]
    if flag in ("-C", "-D", "-A", "-I"):
        position = None
        if flag == "-I" and spec and spec[0].isdigit():
            position, spec = int(spec[0]), spec[1:]
        text = rule_text(spec)
        target = spec[spec.index("-j") + 1] if "-j" in spec else None
        if target and target not in chains and target not in ("REJECT", "DROP", "RETURN", "ACCEPT"):
            return missing(target)
        if flag == "-C":
            return 0 if text in chains[name] else 1
        if flag == "-D":
            if text not in chains[name]:
                print(
                    "iptables: Bad rule (does a matching rule exist in that chain?).",
                    file=sys.stderr,
                )
                return 1
            chains[name].remove(text)
            return 0
        if flag == "-A":
            chains[name].append(text)
            return 0
        chains[name].insert((position or 1) - 1, text)
        return 0
    if flag == "-F":
        chains[name] = []
        return 0
    if flag == "-X":
        if name in BUILTIN or chains[name]:
            return 1
        if any(rule.endswith(f"-j {name}") for rules in chains.values() for rule in rules):
            print(f"iptables: Too many links ({name}).", file=sys.stderr)
            return 1
        del chains[name]
        return 0
    print(f"fake iptables doesn't know {args}", file=sys.stderr)
    return 2


def iptables_restore(args: list[str]) -> int:
    command = "iptables-restore " + " ".join(a for a in args if a != "-w")
    lines = sys.stdin.read().splitlines()  # the writer may still be calling iptables -C
    with locked() as state:
        log(state, command)
        if injected(command.strip()) == "fail" or "--noflush" not in args:
            return 1
        chains = json.loads(json.dumps(table(state, "iptables")))
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or line == "*filter":
                continue
            if line == "COMMIT":
                state["iptables"] = chains
                return 0
            if line.startswith(":"):
                chains[line[1:].split()[0]] = []  # --noflush still empties a declared chain
                continue
            if run_iptables(chains, shlex.split(line)) != 0:
                print(f"iptables-restore: line failed: {line}", file=sys.stderr)
                return 1
        print("iptables-restore: no COMMIT", file=sys.stderr)
        return 1


# docker


def worker_process(running: bool) -> None:
    """The worker's process in the host's process table, under the fake root."""
    path = root() / "proc/4242/cmdline"
    if running:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"python\0-m\0civiscope_api.worker\0")
    else:
        path.unlink(missing_ok=True)


def container_died(state: dict, name: str) -> bool:
    """The container is gone. True if its unit was active: Restart=always starts it again."""
    state["containers"].pop(name, None)
    if name == WORKER:
        worker_process(False)
    for network in state["networks"].values():
        if name in network["containers"]:
            network["containers"].remove(name)
    if name == WORKER and state["units"].get(WORKER) == "active":
        state["units"][WORKER] = "auto-restart"
        return True
    return False


def docker(args: list[str]) -> int:
    command = "docker " + " ".join(args)
    with locked() as state:
        log(state, command)
        mode = injected(command)
        if mode == "fail":
            print("Cannot connect to the Docker daemon", file=sys.stderr)
            return 1
        if mode == "empty":
            return 0
        if mode == "garbage":
            print("WARNING: daemon is restarting, results may be incomplete")
            return 0
        code = run_docker(state, args)
        restart = state.pop("restart", False)
    if restart:
        start_worker()
    return code


def option(args: list[str], name: str) -> str | None:
    for index, arg in enumerate(args):
        if arg == name and index + 1 < len(args):
            return args[index + 1]
        if arg.startswith(name + "="):
            return arg.split("=", 1)[1]
    return None


def run_docker(state: dict, args: list[str]) -> int:
    networks, containers = state["networks"], state["containers"]
    if args[:2] == ["network", "ls"]:
        print("\n".join(networks))
        return 0
    if args[:2] == ["network", "inspect"]:
        name = args[-1]
        if name not in networks:
            print(f"Error: No such network: {name}", file=sys.stderr)
            return 1
        network, fmt = networks[name], option(args, "--format") or ""
        if "range .Containers" in fmt:
            print("".join(f"{c} " for c in network["containers"]))
        elif "{{.Driver}}" in fmt:
            print(f"bridge false false {network['subnet']} {network['bridge']} {network['icc']}")
        elif fmt:
            print(f"{network['subnet']} ipv6=false containers={len(network['containers'])}")
        else:
            print(json.dumps(network))
        return 0
    if args[:2] == ["network", "create"]:
        name = args[-1]
        options = [args[i + 1] for i, a in enumerate(args) if a == "--opt"]
        get = {o.split("=", 1)[0]: o.split("=", 1)[1] for o in options}
        networks[name] = {
            "subnet": option(args, "--subnet"),
            "bridge": get.get("com.docker.network.bridge.name"),
            "icc": get.get("com.docker.network.bridge.enable_icc", "true"),
            "containers": [],
        }
        print("0123abcd")
        return 0
    if args[:2] == ["network", "rm"]:
        name = args[-1]
        if networks.get(name, {}).get("containers"):
            print(f"Error: network {name} has active endpoints", file=sys.stderr)
            return 1
        networks.pop(name, None)
        return 0
    if args[0] == "ps":
        filters = [args[i + 1] for i, arg in enumerate(args) if arg == "--filter"]
        fmt = option(args, "--format") or ""
        for name, container in containers.items():
            status = container.get("state", "running" if container["running"] else "exited")
            if "--all" not in args and status not in ("running", "paused", "restarting"):
                continue
            matches = True
            for item in filters:
                key, value = item.split("=", 1)
                if key == "name" and not re.search(value, "/" + name):
                    matches = False
                if key == "network" and container["network"] != value:
                    matches = False
            if not matches:
                continue
            full = hashlib.sha256(name.encode()).hexdigest()
            if fmt == "{{.ID}} {{.State}}":
                print(f"{full} {status}")
            elif fmt == "{{.ID}} {{.Names}}":
                print(f"{full} {name}")
            else:
                print(full if "--no-trunc" in args else full[:12])
        return 0
    if args[0] == "inspect":
        name = args[-1]
        if name not in containers:
            print(f"Error: No such container: {name}", file=sys.stderr)
            return 1
        network = containers[name]["network"]
        print(f"{network} {network} ")
        return 0
    if args[0] in ("kill", "stop") or args[:2] == ["rm", "-f"]:
        name = args[-1]
        if name not in containers:
            return 0 if args[0] == "rm" else 1
        state["restart"] = container_died(state, name)
        return 0
    if args[0] == "exec":
        return 0  # pg_isready
    if args[:2] == ["image", "inspect"]:
        return 0  # the startup script's check that the API image is pulled
    print(f"fake docker doesn't know {args}", file=sys.stderr)
    return 2


# systemctl


def systemd_dir() -> Path:
    return root() / "etc/systemd/system"


def unit_lines(text: str) -> list[str]:
    """Lines of a unit file with continuations joined."""
    lines, current = [], ""
    for raw in text.splitlines():
        if raw.rstrip().endswith("\\"):
            current += raw.rstrip()[:-1] + " "
            continue
        lines.append(current + raw)
        current = ""
    return lines


def daemon_reload(state: dict) -> None:
    unit = systemd_dir() / f"{WORKER}.service"
    dropins = sorted((systemd_dir() / f"{WORKER}.service.d").glob("*.conf"))
    loaded = {"unit": unit.read_text() if unit.exists() else None, "dropins": {}}
    for path in dropins:
        loaded["dropins"][str(path)] = path.read_text()
    state["loaded"] = loaded
    state["loaded_units"] = sorted(p.name for p in systemd_dir().glob("*") if p.is_file())


def worker_commands(state: dict) -> tuple[list[str], str, dict]:
    loaded = state.get("loaded") or {}
    texts = [loaded.get("unit") or ""] + [loaded["dropins"][k] for k in sorted(loaded["dropins"])]
    pre, start, env = [], "", {}
    for text in texts:
        for line in unit_lines(text):
            key, _, value = line.partition("=")
            if key == "ExecStartPre":
                pre.append(value)
            elif key == "ExecStart":
                start = value
            elif key == "EnvironmentFile":
                path = Path(value.lstrip("-"))
                if path.exists():
                    for env_line in path.read_text().splitlines():
                        name, _, item = env_line.partition("=")
                        env[name] = item
    return pre, start, env


def start_worker() -> int:
    with locked() as state:
        if state["units"].get(WORKER) == "active":
            return 0
        pre, start, env = worker_commands(state)
        if not start:
            print(f"Unit {WORKER}.service not found.", file=sys.stderr)
            return 5
        state["units"][WORKER] = "activating"
    for command in pre:
        ignore = command.startswith("-")
        words = shlex.split(command.lstrip("-"))
        if words[0] == "/usr/bin/docker":
            words[0] = "docker"
        done = subprocess.run(words, check=False)
        if done.returncode != 0 and not ignore:
            with locked() as state:
                state["units"][WORKER] = "failed"
            print(f"{WORKER}.service: ExecStartPre failed: {command}", file=sys.stderr)
            return 1
    for name, value in env.items():
        start = start.replace("${" + name + "}", value)
    network = option(shlex.split(start), "--network") or "default"
    with locked() as state:
        if network != "none" and network not in state["networks"]:
            state["units"][WORKER] = "failed"
            return 1
        state["containers"][WORKER] = {"running": True, "network": network}
        worker_process(True)
        if network != "none":
            state["networks"][network]["containers"].append(WORKER)
        state["units"][WORKER] = "active"
        state.setdefault("starts", []).append(network)
    return 0


def systemctl(args: list[str]) -> int:
    command = "systemctl " + " ".join(args)
    verb, rest = args[0], args[1:]
    names = [n.removesuffix(".service") for n in rest if not n.startswith("-")]
    with locked() as state:
        log(state, command)
        mode = injected(command)
        if mode == "fail":
            return 1
        if verb == "daemon-reload":
            daemon_reload(state)
            return 0
        if verb == "is-active":
            status = state["units"].get(names[0], "inactive")
            print(status)
            return 0 if status == "active" else 3
        if verb == "show":
            print(" ".join(sorted((state.get("loaded") or {}).get("dropins", {}))))
            return 0
        if verb == "reset-failed":
            return 0
        if verb == "stop":
            unit = names[0]
            if unit == WORKER:
                state["units"][WORKER] = "deactivating"  # an explicit stop: no restart
                if mode != "orphan" and WORKER in state["containers"]:
                    container_died(state, WORKER)
            state["units"][unit] = "inactive"
            return 0
        if verb == "start" and names[0] != WORKER:
            if names[0] not in state.get("loaded_units", []):
                print(f"Failed to start {names[0]}: Unit not found.", file=sys.stderr)
                return 5
            state["units"][names[0]] = "active"
            return 0
    if verb == "start":
        return start_worker()
    print(f"fake systemctl doesn't know {args}", file=sys.stderr)
    return 2


def conntrack(args: list[str]) -> int:
    with locked() as state:
        log(state, "conntrack " + " ".join(args))
        if "-D" in args:
            state["conntrack"] = 0
        elif "-L" in args:
            for _ in range(state.get("conntrack", 0)):
                print("tcp 6 431999 ESTABLISHED src=172.30.86.2 dst=151.101.0.144 dport=443")
    return 0


def ip(args: list[str]) -> int:
    """`ip -o link show master <bridge>`: one line per port, as the kernel lists them."""
    command = "ip " + " ".join(args)
    with locked() as state:
        log(state, command)
        if injected(command) == "fail":
            print("RTNETLINK answers: Operation not permitted", file=sys.stderr)
            return 2
        if args[:3] != ["-o", "link", "show"] or "master" not in args:
            print(f"fake ip doesn't know {args}", file=sys.stderr)
            return 2
        bridge = args[args.index("master") + 1]
        networks = [n for n in state["networks"].values() if n["bridge"] == bridge]
        if not networks:
            print(f'Device "{bridge}" does not exist.', file=sys.stderr)
            return 1
        ports = sum(len(n["containers"]) for n in networks) + state.get("ghost_ports", 0)
        for number in range(ports):
            print(
                f"{40 + number}: veth{number}@if{3 + number}: <BROADCAST,MULTICAST,UP,LOWER_UP> "
                f"mtu 1500 qdisc noqueue master {bridge} state UP mode DEFAULT group default"
            )
    return 0


def main() -> int:
    tool, args = Path(sys.argv[1]).name, sys.argv[2:]
    if tool in ("iptables", "ip6tables"):
        return iptables(tool, args)
    if tool == "iptables-restore":
        return iptables_restore(args)
    if tool == "docker":
        return docker(args)
    if tool == "systemctl":
        return systemctl(args)
    if tool == "conntrack":
        return conntrack(args)
    if tool == "ip":
        return ip(args)
    print(f"fake host doesn't provide {tool}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
