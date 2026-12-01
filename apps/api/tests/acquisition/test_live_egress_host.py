"""live-egress.sh on a stand-in VM (fake_host.py), with failures injected at each step.

The scripts run unchanged; the commands they call are fakes that keep their state in a file,
and the fake systemctl runs the worker unit's real ExecStartPre lines, so the hold drop-in, the
preflight and the rules all run. B1's worker unit and the startup script's boot block are read
from prepare-vm.sh, and a reboot is what Container-Optimized OS does: /etc rebuilt, iptables
empty, processes gone, Docker's networks kept, then that boot block, unchanged. The VM has bash 5
and GNU date, so this skips without them.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
LIVE_EGRESS = REPO / "deploy/google-cloud/live-egress"
FAKE_HOST = Path(__file__).with_name("fake_host.py")
PIN = "151.101.0.144"
WORKER = "civiscope-citizen-worker"
OUT_CHAIN = "CIVISCOPE-CITIZEN-WORKER"
TIMER = "civiscope-live-egress-cutoff.timer"
PROJECT = "civiscope-citizen-test"
API_IMAGE = f"europe-west9-docker.pkg.dev/{PROJECT}/citizen/api@sha256:{'a' * 64}"
# The startup script writes units to /etc/systemd/system: under the fake root here.
INSTALL = """#!/bin/bash
args=()
for arg in "$@"; do
  [[ "$arg" == /etc/* ]] && arg="$CIVISCOPE_HOST_ROOT$arg"
  args+=("$arg")
done
exec /usr/bin/install "${args[@]}"
"""
FENCED_OUT = ["-j REJECT --reject-with icmp-port-unreachable"]


def vm_like() -> bool:
    try:
        bash = subprocess.run(
            ["bash", "-c", "echo ${BASH_VERSINFO[0]}"], capture_output=True, text=True, check=True
        )
        subprocess.run(["date", "-u", "-d", "@0"], capture_output=True, check=True)
        subprocess.run(["timeout", "1", "true"], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return False
    return int(bash.stdout.strip() or 0) >= 4


pytestmark = pytest.mark.skipif(not vm_like(), reason="needs bash 4+, GNU date and timeout")


def worker_unit() -> str:
    text = (REPO / "deploy/google-cloud/citizen/prepare-vm.sh").read_text()
    start = text.index("cat > \"$out/civiscope-citizen-worker.service\" <<'UNIT'\n")
    body = text[start:].split("\n", 1)[1]
    return body[: body.index("\nUNIT\n") + 1]


def startup_block() -> str:
    """What prepare-vm.sh appends to postgres-startup-citizen.sh: the part that runs at boot."""
    text = (REPO / "deploy/google-cloud/citizen/prepare-vm.sh").read_text()
    start = text.index('sed "s/@PROJECT@/$project/g" >> "$out/postgres-startup-citizen.sh"')
    body = text[start:].split("\n", 1)[1]
    return body[: body.index("\nBASH\n") + 1].replace("@PROJECT@", PROJECT)


def utc(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


FIXTURE_ENV = "HOSTED_SOURCE_PROFILES=citizen-rehearsal\nHOSTED_FIXTURE_COLLECTION=true\n"


def live_env(until: str) -> str:
    return (
        "HOSTED_SOURCE_PROFILES=govuk-news\nHOSTED_FIXTURE_COLLECTION=false\n"
        f"HOSTED_LIVE_UNTIL={until}\n"
    )


class Host:
    def __init__(self, tmp: Path):
        self.root = tmp / "root"
        self.bin = tmp / "bin"
        self.state_file = tmp / "state.json"
        self.fail_file = tmp / "fail.json"
        self.systemd = self.root / "etc/systemd/system"
        self.ops = self.root / "var/lib/civiscope/operations"
        self.dropin = self.systemd / f"{WORKER}.service.d/live-egress.conf"
        self.hold_dropin = self.systemd / f"{WORKER}.service.d/00-live-egress-hold.conf"
        self.hold = self.ops / "live-egress-hold"
        self.installed = self.ops / "live-egress"
        self.until = utc(datetime.now(UTC) + timedelta(days=1))
        for path in (self.bin, self.systemd, self.ops):
            path.mkdir(parents=True)
        for tool in ("iptables", "ip6tables", "iptables-restore", "docker", "systemctl",
                     "conntrack", "ip"):  # fmt: skip
            wrapper = self.bin / tool
            wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_HOST}" {tool} "$@"\n')
            wrapper.chmod(0o755)
        builtin = {name: [] for name in ("INPUT", "FORWARD", "OUTPUT", "DOCKER-USER")}
        self.save({
            "iptables": builtin, "ip6tables": json.loads(json.dumps(builtin)), "networks": {},
            "containers": {}, "units": {}, "conntrack": 0,
        })  # fmt: skip
        (self.ops / f"{WORKER}.service").write_text(worker_unit())
        (self.ops / "worker.env").write_text(FIXTURE_ENV)
        (self.ops / "images.env").write_text(f"API_IMAGE={API_IMAGE}\n")
        (self.ops / "worker.active").write_text("")
        self.boot_bin = tmp / "boot-bin"
        self.boot_bin.mkdir()
        (self.boot_bin / "install").write_text(INSTALL)
        (self.boot_bin / "install").chmod(0o755)
        self.boot_script = tmp / "startup.sh"
        self.boot_script.write_text(f'set -euo pipefail\noperations="$1"\n{startup_block()}')
        self.boot()
        assert self.worker() == "none"

    @property
    def env(self) -> dict:
        return {
            **os.environ,
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "CIVISCOPE_HOST_ROOT": str(self.root),
            "FAKE_HOST_STATE": str(self.state_file),
            "FAKE_HOST_FAIL": str(self.fail_file),
        }

    def state(self) -> dict:
        return json.loads(self.state_file.read_text())

    def save(self, state: dict) -> None:
        self.state_file.write_text(json.dumps(state))

    def run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(LIVE_EGRESS / "live-egress.sh"), *args],
            env=self.env, capture_output=True, text=True, check=False, timeout=120,
        )  # fmt: skip

    def systemctl(self, *args: str) -> int:
        return subprocess.run(
            [str(self.bin / "systemctl"), *args], env=self.env, capture_output=True, check=False
        ).returncode

    def fail(self, *rules: dict) -> None:
        self.fail_file.write_text(json.dumps(list(rules)))

    def heal(self) -> None:
        self.fail_file.unlink(missing_ok=True)

    def worker(self) -> str | None:
        """The running worker container's network, None if none runs."""
        container = self.state()["containers"].get(WORKER)
        return container["network"] if container and container["running"] else None

    def unit(self, name: str = WORKER) -> str:
        return self.state()["units"].get(name, "inactive")

    def chain(self, name: str = OUT_CHAIN) -> list[str] | None:
        return self.state()["iptables"].get(name)

    def nothing_installed(self) -> bool:
        state = self.state()
        return (
            not self.dropin.exists()
            and not self.installed.exists()
            and not (self.systemd / TIMER).exists()
            and not any(name.startswith("CIVISCOPE") for name in state["iptables"])
            and WORKER not in state["networks"]
            and not any("-j DROP" in rule for rule in state["iptables"]["DOCKER-USER"])
        )

    def held(self) -> bool:
        return (
            self.hold.exists()
            and not (self.ops / "worker.active").exists()
            and (self.ops / "worker.active.held").exists()
        )

    def enable(self) -> subprocess.CompletedProcess:
        return self.run("enable", PIN, "--until", self.until)

    def go_live(self) -> None:
        done = self.enable()
        assert done.returncode == 0, done.stdout + done.stderr
        (self.ops / "worker.env").write_text(live_env(self.until))
        assert self.systemctl("stop", WORKER) == 0
        assert self.systemctl("start", WORKER) == 0
        assert self.worker() == WORKER
        state = self.state()
        state["conntrack"] = 15
        self.save(state)

    def boot(self) -> subprocess.CompletedProcess:
        """The startup script's boot block from prepare-vm.sh, as the VM runs it. It never
        fails the startup script: a failed live-egress boot step only keeps the worker off."""
        done = subprocess.run(
            ["bash", str(self.boot_script), str(self.ops)],
            env={**self.env, "PATH": f"{self.boot_bin}{os.pathsep}{self.env['PATH']}"},
            capture_output=True, text=True, check=False, timeout=120,
        )  # fmt: skip
        assert done.returncode == 0, done.stdout + done.stderr
        return done

    def reboot(self) -> subprocess.CompletedProcess:
        state = self.state()
        builtin = {name: [] for name in ("INPUT", "FORWARD", "OUTPUT", "DOCKER-USER")}
        state["iptables"] = builtin
        state["ip6tables"] = json.loads(json.dumps(builtin))
        for network in state["networks"].values():
            network["containers"] = []
        state.update(containers={}, units={}, loaded=None, loaded_units=[], conntrack=0)
        self.save(state)
        shutil.rmtree(self.root / "etc")
        shutil.rmtree(self.root / "proc", ignore_errors=True)
        self.systemd.mkdir(parents=True)
        return self.boot()


def log_since(host: Host, mark: int) -> list[str]:
    return host.state()["log"][mark:]


def fence_commits(lines: list[str]) -> list[int]:
    return [i for i, line in enumerate(lines) if line.startswith("iptables-restore")]


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path)


def test_enable_arms_the_cutoff_before_the_drop_in_and_starts_nothing(host):
    done = host.enable()
    assert done.returncode == 0, done.stdout + done.stderr
    assert host.state()["starts"] == ["none"]  # the worker kept running on --network=none
    assert host.unit(TIMER) == "active"
    assert "OnCalendar=" in (host.systemd / TIMER).read_text()
    assert str(host.dropin) in host.state()["loaded"]["dropins"]
    assert host.chain()[-1] == FENCED_OUT[0] and len(host.chain()) > 2
    log = host.state()["log"]
    timer_started = log.index(f"systemctl start {TIMER}")
    assert (
        max(i for i, line in enumerate(log) if line.startswith("iptables-restore")) < timer_started
    )
    # The drop-in comes last: the reload that loads it is after the timer is up.
    last_reload = max(i for i, line in enumerate(log) if line == "systemctl daemon-reload")
    assert last_reload > timer_started


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        ("nothing", None),
        ("no HOSTED_LIVE_UNTIL", "needs HOSTED_LIVE_UNTIL"),
        ("HOSTED_LIVE_UNTIL after the host cutoff", "no later than live egress"),
        ("cutoff timer stopped", "cutoff timer isn't armed"),
        ("cutoff timer edited", "cutoff timer isn't armed"),
        ("end time passed", "live egress ended"),
        ("hold marker", "held"),
    ],
)
def test_a_live_start_needs_both_cutoffs_and_no_hold(host, change, refusal):
    assert host.enable().returncode == 0
    later = utc(datetime.now(UTC) + timedelta(days=2))
    env = {
        "no HOSTED_LIVE_UNTIL": live_env("").replace("HOSTED_LIVE_UNTIL=\n", ""),
        "HOSTED_LIVE_UNTIL after the host cutoff": live_env(later),
    }.get(change, live_env(host.until))
    (host.ops / "worker.env").write_text(env)
    if change == "cutoff timer stopped":
        host.systemctl("stop", TIMER)
    elif change == "cutoff timer edited":
        timer = host.systemd / TIMER
        timer.write_text(timer.read_text().replace("AccuracySec=1s", "AccuracySec=1d"))
    elif change == "end time passed":
        settings = host.installed / "live-egress.env"
        text = settings.read_text().splitlines()
        settings.write_text("\n".join(
            "LIVE_EGRESS_UNTIL=1000" if line.startswith("LIVE_EGRESS_UNTIL=") else line
            for line in text
        ) + "\n")  # fmt: skip
    elif change == "hold marker":
        host.hold.write_text("2026-12-01T00:00:00Z by hand\n")
    host.systemctl("stop", WORKER)
    started = host.systemctl("start", WORKER)
    if refusal is None:
        assert started == 0 and host.worker() == WORKER
    else:
        assert started != 0 and host.worker() is None and host.unit() == "failed"


ENABLE_STEPS = {
    "rules commit": {"cmd": "iptables-restore", "mode": "fail", "times": 1},
    "bridge creation": {"cmd": "docker network create", "mode": "fail"},
    "timer reload": {"cmd": "systemctl daemon-reload", "mode": "fail", "times": 1},
    "timer start": {"cmd": f"systemctl start {TIMER}", "mode": "fail"},
    "timer check": {"cmd": f"systemctl is-active {TIMER}", "mode": "fail", "times": 1},
    "drop-in reload": {"cmd": "systemctl daemon-reload", "mode": "fail", "skip": 1, "times": 1},
    "drop-in check": {"cmd": "systemctl show", "mode": "fail", "times": 1},
}


@pytest.mark.parametrize("step", ENABLE_STEPS)
def test_a_failed_enable_leaves_nothing_live(host, step):
    """Review counterexample: the drop-in was written before the transient timer, so a failed
    timer left the worker able to start live with no cutoff."""
    host.fail(ENABLE_STEPS[step])
    done = host.enable()
    assert done.returncode == 1, done.stdout + done.stderr
    assert "enable failed" in done.stderr
    host.heal()
    assert host.nothing_installed(), host.state()
    assert host.worker() == "none" and not host.held()  # it wasn't on the bridge: untouched
    (host.ops / "worker.env").write_text(live_env(host.until))
    host.systemctl("stop", WORKER)
    host.systemctl("start", WORKER)
    assert host.worker() == "none"


@pytest.mark.parametrize("step", ["rules commit", "timer start", "drop-in check"])
def test_a_failed_new_pin_leaves_the_live_worker_stopped_and_held(host, step):
    host.go_live()
    rule = {**ENABLE_STEPS[step]}
    if step == "rules commit":
        rule["skip"] = 0  # enable's own apply is the first restore once the worker is stopped
    host.fail(rule)
    done = host.enable()
    assert done.returncode == 1
    host.heal()
    assert host.worker() is None and host.unit() in ("inactive", "failed")
    assert host.held() and "enable failed" in host.hold.read_text()
    assert not host.dropin.exists() and not (host.systemd / TIMER).exists()


def test_contain_stops_fences_and_holds(host):
    host.go_live()
    done = host.run("contain")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "contained:" in done.stdout
    assert host.worker() is None and host.unit() == "inactive"
    assert host.chain() == FENCED_OUT and host.state()["conntrack"] == 0
    assert host.held() and str(host.hold_dropin) in host.state()["loaded"]["dropins"]
    assert host.systemctl("start", WORKER) != 0 and host.worker() is None
    host.reboot()
    assert host.worker() is None and host.held()


# Each case: injected failures, then whether contain can still say "contained" (the worker
# checked down, fenced and held), and the step it must name otherwise.
CONTAIN_FAILURES = {
    "fence commit": (
        [{"cmd": "iptables-restore", "mode": "fail"}], "fence (emergency)",
    ),
    "fence verification": (
        [{"cmd": f"iptables -S {OUT_CHAIN}", "mode": "fail"}], "fence (emergency)",
    ),
    "fence and the emergency rules": (
        [{"cmd": "iptables-restore", "mode": "fail"}, {"cmd": "iptables -I", "mode": "fail"}],
        "fence (failed)",
    ),
    "hold drop-in": ([{"cmd": "systemctl daemon-reload", "mode": "fail"}], "hold drop-in"),
    "systemctl stop": ([{"cmd": f"systemctl stop {WORKER}", "mode": "fail"}], None),
    "systemctl stop leaves the container": (
        [{"cmd": f"systemctl stop {WORKER}", "mode": "orphan"}], None,
    ),
    "systemctl stop, and no hold drop-in": (
        [{"cmd": f"systemctl stop {WORKER}", "mode": "fail"},
         {"cmd": "systemctl daemon-reload", "mode": "fail"}],
        "hold drop-in",
    ),
    "the worker survives every stop": (
        [{"cmd": f"systemctl stop {WORKER}", "mode": "fail"},
         {"cmd": f"docker kill {WORKER}", "mode": "fail"},
         {"cmd": f"docker rm -f {WORKER}", "mode": "fail"}],
        "worker stop",
    ),
    "Docker doesn't answer": ([{"cmd": "docker ps", "mode": "fail"}], "worker stop"),
}  # fmt: skip


@pytest.mark.parametrize("case", [*CONTAIN_FAILURES, "hold marker", "worker.active"])
def test_contain_tries_every_step_and_never_claims_more(host, case):
    """Review counterexample: under set -e a failed fence ended contain before the stop, and
    "contained" was printed without checking the container."""
    host.go_live()
    if case == "hold marker":
        failures, named = [], "hold marker"
        (host.ops / "live-egress-hold.new").mkdir()
    elif case == "worker.active":
        failures, named = [], "moving worker.active aside"
        (host.ops / "worker.active.held" / "worker.active" / "x").mkdir(parents=True)
    else:
        failures, named = CONTAIN_FAILURES[case]
    host.fail(*failures)
    done = host.run("contain")
    host.heal()
    log = host.state()["log"]
    # Every step ran, whatever failed before it.
    assert any(line.startswith(f"systemctl stop {WORKER}") for line in log)
    assert any(line.startswith("iptables-restore") or line.startswith("iptables -I")
               for line in log)  # fmt: skip
    if named is None:
        assert done.returncode == 0, done.stdout + done.stderr
        assert "contained:" in done.stdout
    else:
        assert done.returncode == 1, done.stdout + done.stderr
        assert "CONTAINMENT INCOMPLETE" in done.stderr and named in done.stderr
        assert "contained:" not in done.stdout
    if case in ("the worker survives every stop", "Docker doesn't answer"):
        expected = "RUNNING" if case.startswith("the worker") else "UNKNOWN"
        assert f"worker container {expected}" in done.stdout
        return
    assert host.worker() is None, done.stdout + done.stderr
    assert host.unit() in ("inactive", "failed")
    # Nothing restarted live along the way.
    assert host.state()["starts"].count(WORKER) == 1


# From the given call on, Docker or the kernel gives no clear answer, while the worker may still
# be there. Whichever step that hits, the final check runs last and can't pass.
UNCLEAR = {
    "docker ps fails": {"cmd": "docker ps", "mode": "fail"},
    "docker ps prints a warning": {"cmd": "docker ps", "mode": "garbage"},
    "ip fails": {"cmd": "ip", "mode": "fail"},
    "docker network inspect fails": {"cmd": "docker network inspect", "mode": "fail"},
}


@pytest.fixture(scope="module")
def contain_calls(tmp_path_factory) -> dict[str, int]:
    """How many calls of each kind a clean contain makes, on its own host."""
    host = Host(tmp_path_factory.mktemp("count"))
    host.go_live()
    mark = len(host.state()["log"])
    assert host.run("contain").returncode == 0
    lines = log_since(host, mark)
    return {
        case: sum(1 for line in lines if line == rule["cmd"] or line.startswith(rule["cmd"] + " "))
        for case, rule in UNCLEAR.items()
    }


@pytest.mark.parametrize("where", ["first", "middle", "last"])
@pytest.mark.parametrize("case", UNCLEAR)
def test_an_unclear_inventory_is_never_contained(host, contain_calls, case, where):
    """Review finding: a failed or unclear Docker answer must never end in "contained". The
    "last" case is the final check alone: every step before it got clear answers."""
    calls = contain_calls[case]
    assert calls >= 1
    skip = {"first": 0, "middle": calls // 2, "last": calls - 1}[where]
    host.go_live()
    host.fail({**UNCLEAR[case], "skip": skip})
    done = host.run("contain")
    host.heal()
    assert done.returncode == 1, done.stdout + done.stderr
    assert "contained:" not in done.stdout
    assert "CONTAINMENT INCOMPLETE" in done.stderr


@pytest.mark.parametrize("stop", ["fail", "orphan"])
def test_docker_losing_track_of_a_live_worker_is_not_contained(host, stop):
    """Docker answers, with nothing, while the worker survives every stop on the bridge: the
    kernel's bridge port and the process table still show it. With "orphan" the unit is down,
    so the container is all that's left (8384a50 said "contained" here)."""
    host.go_live()
    host.fail(
        {"cmd": f"systemctl stop {WORKER}", "mode": stop},
        {"cmd": f"docker kill {WORKER}", "mode": "fail"},
        {"cmd": f"docker rm -f {WORKER}", "mode": "fail"},
        {"cmd": "docker ps", "mode": "empty"},
    )
    done = host.run("contain")
    host.heal()
    assert done.returncode == 1 and "contained:" not in done.stdout
    assert host.worker() == WORKER and host.chain() == FENCED_OUT


def test_a_port_docker_doesnt_know_is_not_contained(host):
    host.go_live()
    state = host.state()
    state["ghost_ports"] = 1
    host.save(state)
    done = host.run("contain")
    assert done.returncode == 1 and "contained:" not in done.stdout
    assert "worker container UNKNOWN" in done.stdout


@pytest.mark.parametrize("case", UNCLEAR)
def test_disable_never_unfences_a_worker_it_cant_see(host, case):
    """With an unclear answer, disable may fail, but the worker is stopped or the bridge stays
    fenced: never a live worker on an open bridge."""
    host.go_live()
    host.fail(UNCLEAR[case])
    done = host.run("disable")
    host.heal()
    on_bridge = host.worker() == WORKER
    rules = host.state()["iptables"]
    fenced = host.chain() == FENCED_OUT or any("-j DROP" in r for r in rules["DOCKER-USER"])
    assert not on_bridge or fenced, (done.stdout + done.stderr, rules)
    if done.returncode == 0:
        assert host.nothing_installed() and not on_bridge


def test_contain_reports_a_worker_that_restarts_live(host):
    """systemctl stop fails, so contain kills the container under an active unit, and systemd
    restarts it. With neither hold file written, the restart passes preflight, apply opens the
    chains again and the worker is back on the bridge: contain says so, and fences again."""
    host.go_live()
    host.fail({"cmd": f"systemctl stop {WORKER}", "mode": "fail"})
    (host.ops / "live-egress-hold.new").mkdir()
    host.hold_dropin.parent.mkdir(parents=True, exist_ok=True)
    (host.hold_dropin.parent / "00-live-egress-hold.conf.new").mkdir()
    done = host.run("contain")
    host.heal()
    assert done.returncode == 1
    assert "contained:" not in done.stdout
    assert "worker container RUNNING" in done.stdout
    assert host.worker() == WORKER and host.state()["starts"].count(WORKER) > 1
    assert host.chain() == FENCED_OUT  # fenced again after the restart opened it


def test_the_cutoff_holds_the_worker_like_contain(host):
    host.go_live()
    done = host.run("cutoff")
    assert done.returncode == 0, done.stdout + done.stderr
    assert host.hold.read_text().split(" ", 1)[1].startswith(f"cutoff at {host.until}")
    assert host.worker() is None and host.held()
    assert host.systemctl("start", WORKER) != 0
    host.reboot()
    assert host.worker() is None


def test_a_reboot_in_the_live_window_restores_it_before_the_worker_starts(host):
    """Review requirement: a reboot during an active live window. The boot block fences the
    bridge Docker brought back, puts the cutoff timer and the drop-in back as enable left them,
    and only then starts the worker, which goes live through preflight with both cutoffs."""
    host.go_live()
    mark = len(host.state()["log"])
    booted = host.reboot()
    assert "live window restored" in booted.stdout, booted.stdout + booted.stderr
    lines = log_since(host, mark)
    start = lines.index(f"systemctl start --no-block {WORKER}.service")
    assert fence_commits(lines)[0] < lines.index(f"systemctl start {TIMER}") < start
    assert host.unit(TIMER) == "active" and str(host.dropin) in host.state()["loaded"]["dropins"]
    assert host.worker() == WORKER and host.chain() != FENCED_OUT  # live, through preflight
    assert not host.held()


def test_a_reboot_past_the_cutoff_contains_and_holds(host):
    """The VM was down when the window ended, so the cutoff timer never ran: boot does it."""
    host.go_live()
    settings = host.installed / "live-egress.env"
    settings.write_text(
        "\n".join(
            "LIVE_EGRESS_UNTIL=1000" if line.startswith("LIVE_EGRESS_UNTIL=") else line
            for line in settings.read_text().splitlines()
        )
        + "\n"
    )
    booted = host.reboot()
    assert "contained:" in booted.stdout, booted.stdout + booted.stderr
    assert "passed while the VM was down" in host.hold.read_text()
    assert host.worker() is None and host.held() and host.chain() == FENCED_OUT
    assert host.state()["starts"].count(WORKER) == 1  # only the start before the reboot


@pytest.mark.parametrize(
    "failure",
    [
        {"cmd": f"systemctl start {TIMER}", "mode": "fail"},
        {"cmd": "systemctl show", "mode": "fail"},
        {"cmd": "iptables-restore", "mode": "fail"},
    ],
    ids=["timer", "drop-in", "fence"],
)
def test_a_reboot_that_cant_restore_the_window_keeps_the_worker_off(host, failure):
    host.go_live()
    host.fail(failure)
    booted = host.reboot()
    host.heal()
    assert host.worker() is None, booted.stdout + booted.stderr
    assert host.held() or host.hold.exists()
    assert not host.dropin.exists()
    rules = host.state()["iptables"]
    fenced = host.chain() == FENCED_OUT or any("-j DROP" in r for r in rules["DOCKER-USER"])
    assert fenced, rules


def test_a_hold_survives_reboots_even_with_worker_active_back(host):
    """Persistent hold: after contain, a reboot puts the hold drop-in back and fences the
    bridge, and the boot block doesn't start the worker even if someone put worker.active
    back by hand."""
    host.go_live()
    assert host.run("contain").returncode == 0
    (host.ops / "worker.active").write_text("")
    booted = host.reboot()
    assert "boot: held" in booted.stdout, booted.stdout + booted.stderr
    assert host.worker() is None and host.chain() == FENCED_OUT
    assert str(host.hold_dropin) in host.state()["loaded"]["dropins"]
    assert not (host.ops / "worker.active").exists()
    assert host.systemctl("start", WORKER) != 0


def test_a_hold_after_disable_survives_reboots(host):
    """disable removed everything installed, so no boot step runs: the marker alone keeps the
    boot block from starting the worker."""
    host.go_live()
    assert host.run("disable").returncode == 0
    (host.ops / "worker.active").write_text("")
    host.reboot()
    assert host.worker() is None and host.hold.exists()


def test_boot_on_a_host_without_live_egress_changes_nothing(host):
    done = host.run("boot")
    assert done.returncode == 0 and "nothing of live egress" in done.stdout
    assert host.nothing_installed()


def test_disable_never_starts_the_worker_and_holds_a_live_one(host):
    host.go_live()
    done = host.run("disable")
    assert done.returncode == 0, done.stdout + done.stderr
    assert host.nothing_installed() and host.held()
    assert host.worker() is None and host.state()["starts"] == ["none", WORKER]


def test_disable_keeps_the_hold_from_containment(host):
    host.go_live()
    assert host.run("contain").returncode == 0
    marker = host.hold.read_text()
    assert host.run("disable").returncode == 0
    assert host.nothing_installed() and host.held() and host.hold.read_text() == marker


def test_disable_leaves_a_worker_off_the_bridge_alone(host):
    assert host.enable().returncode == 0
    done = host.run("disable")
    assert done.returncode == 0, done.stdout + done.stderr
    assert host.nothing_installed() and not host.held() and host.worker() == "none"


def test_disable_keeps_the_fence_when_the_worker_wont_stop(host):
    host.go_live()
    host.fail(
        {"cmd": f"systemctl stop {WORKER}", "mode": "fail"},
        {"cmd": f"docker kill {WORKER}", "mode": "fail"},
        {"cmd": f"docker rm -f {WORKER}", "mode": "fail"},
    )
    done = host.run("disable")
    host.heal()
    assert done.returncode == 1
    assert host.chain() == FENCED_OUT and WORKER in host.state()["networks"]
    assert not host.dropin.exists()


def test_release_needs_disable_and_fixture_settings_and_starts_nothing(host):
    host.go_live()
    assert host.run("contain").returncode == 0
    refused = host.run("release")
    assert refused.returncode == 1 and "run disable first" in refused.stderr
    assert host.run("disable").returncode == 0
    refused = host.run("release")
    assert refused.returncode == 1 and "still has live settings" in refused.stderr
    (host.ops / "worker.env").write_text(FIXTURE_ENV)
    done = host.run("release")
    assert done.returncode == 0, done.stdout + done.stderr
    assert not host.hold.exists() and (host.ops / "worker.active").exists()
    assert not host.hold_dropin.exists() and host.worker() is None
    assert host.systemctl("start", WORKER) == 0 and host.worker() == "none"


def test_enable_refuses_while_held(host):
    host.go_live()
    assert host.run("contain").returncode == 0
    assert host.run("disable").returncode == 0
    done = host.enable()
    assert done.returncode == 1 and "run release first" in done.stderr
    assert host.nothing_installed()
