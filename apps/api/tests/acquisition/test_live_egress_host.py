"""live-egress.sh on a stand-in VM (fake_host.py), with failures injected at each step.

The scripts run unchanged; the commands they call are fakes that keep their state in a file,
and the fake systemctl runs the worker unit's real ExecStartPre lines, so the hold drop-in, the
preflight and the rules all run. B1's worker unit is read from prepare-vm.sh, and a reboot is
what Container-Optimized OS does: /etc rebuilt, iptables empty, Docker's networks kept, then the
startup script's worker logic. The VM has bash 5 and GNU date, so this skips without them.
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
                     "conntrack"):  # fmt: skip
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
        (self.ops / "worker.active").write_text("")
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

    def boot(self) -> None:
        """What postgres-startup-citizen.sh does for the worker at boot."""
        if (self.ops / "worker.active").exists():
            shutil.copy(self.ops / f"{WORKER}.service", self.systemd)
            assert self.systemctl("daemon-reload") == 0
            self.systemctl("start", WORKER)

    def reboot(self) -> None:
        state = self.state()
        builtin = {name: [] for name in ("INPUT", "FORWARD", "OUTPUT", "DOCKER-USER")}
        state["iptables"] = builtin
        state["ip6tables"] = json.loads(json.dumps(builtin))
        for network in state["networks"].values():
            network["containers"] = []
        state.update(containers={}, units={}, loaded=None, loaded_units=[], conntrack=0)
        self.save(state)
        shutil.rmtree(self.root / "etc")
        self.systemd.mkdir(parents=True)
        self.boot()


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


def test_a_reboot_while_live_comes_back_without_egress(host):
    """COS rebuilds /etc: the drop-in and the timer go, the worker comes back on
    --network=none. Its own HOSTED_LIVE_UNTIL stays in worker.env (test_live_worker_gate.py)."""
    host.go_live()
    host.reboot()
    assert host.worker() == "none"
    assert not host.dropin.exists() and host.unit(TIMER) == "inactive"
    status = host.run("status")
    assert f"chain {OUT_CHAIN}: absent" in status.stdout
    # Docker keeps the bridge; boot fences it again and starts nothing.
    done = host.run("boot")
    assert done.returncode == 0, done.stdout + done.stderr
    assert host.chain() == FENCED_OUT and host.worker() == "none"
    assert host.state()["starts"].count(WORKER) == 1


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
