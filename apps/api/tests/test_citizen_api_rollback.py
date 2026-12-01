"""The early D1 rollback (deploy/google-cloud/citizen/restore-c-api.sh) and the next boot after it.

The script runs against a temporary operations directory with systemctl, docker, curl and touch
stubbed. The stubs act like the VM: starting the API unit runs the image in images.env with
api.env, /ready answers with the access mode of the profile the API was started with, and the
worker unit and containers report what was started. Each stub can run an injected event right
before its n-th call ($STATE/on-<event>-<n>), which is how a failure lands at a given step of the
rollback. The reboot runs the real startup block that prepare-vm.sh appends to
postgres-startup-citizen.sh.

The success invariant: api.active only exists while the API answers ready in read_only mode on
C's image with C's files, the worker is positively stopped, and the script holds the lifecycle
lock. Any failure leaves api.active absent, and the next boot then starts the worker only if
worker.active is there.
"""

import fcntl
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from civiscope_api.main import ReadinessResponse

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "deploy/google-cloud/citizen/restore-c-api.sh"
PROJECT = "civiscope-citizen-test"
REGISTRY = f"europe-west9-docker.pkg.dev/{PROJECT}/citizen/api@sha256:"
C_IMAGE = REGISTRY + "c" * 64
D1_IMAGE = REGISTRY + "d" * 64
API = "civiscope-citizen-api"
WORKER = "civiscope-citizen-worker"

C_PROFILE = """\
CHECKPOINT_ENVIRONMENT=hosted
HOSTED_API_ENABLED=true
HOSTED_PARTICIPATION=open
HOSTED_ACCESS_MODE=read_only
HOSTED_SOURCE_PROFILES=[]
HOSTED_FIXTURE_COLLECTION=false
HOSTED_REGISTRATION_ENABLED=false
"""
D1_PROFILE = C_PROFILE + 'HOSTED_SIGN_IN_PROVIDERS=["google.com"]\n'

FIRE = r"""#!/bin/bash
# Runs $STATE/on-<event>-<n> right before the n-th call of this event.
fire() {
  local count
  count=$(( $(cat "$STATE/count-$1" 2>/dev/null || echo 0) + 1 ))
  echo "$count" > "$STATE/count-$1"
  if [[ -f "$STATE/on-$1-$count" ]]; then
    bash "$STATE/on-$1-$count"
  fi
}
"""

STUBS = {
    "systemctl": r"""
printf 'systemctl %s\n' "$*" >> "$STATE/log"
command=$1
shift
units=()
for arg in "$@"; do
  [[ "$arg" = --* ]] || units+=("${arg%.service}")
done
case "$command" in
  daemon-reload) ;;
  start|restart)
    fire "systemctl-$command"
    for unit in "${units[@]}"; do
      [[ ! -e "$STATE/$unit.fails" ]] || exit 1
      # What the unit runs: the image in images.env, with api.env for the API.
      sed -n 's/^API_IMAGE=//p' "$OPS/images.env" > "$STATE/$unit.image"
      if [[ "$unit" = civiscope-citizen-api ]]; then
        cp "$OPS/api.env" "$STATE/$unit.env"
      fi
      : > "$STATE/$unit.running"
    done
    ;;
  is-active)
    fire systemctl-is-active
    [[ -e "$STATE/${units[0]}.running" ]]
    ;;
  show)
    fire show-worker
    unit=${units[0]}
    [[ ! -e "$STATE/show.fails" ]] || exit 1
    if [[ -e "$STATE/$unit.show" ]]; then
      cat "$STATE/$unit.show"
    elif [[ -e "$STATE/$unit.running" ]]; then
      printf 'MainPID=4242\nLoadState=loaded\nActiveState=active\nSubState=running\n'
    else
      # systemd prints the properties in its own order, not the order asked for.
      load=not-found
      [[ ! -e "$STATE/$unit.installed" ]] || load=loaded
      printf 'MainPID=0\nLoadState=%s\nActiveState=inactive\nSubState=dead\n' "$load"
    fi
    ;;
  *) exit 2 ;;
esac
""",
    "curl": r"""
printf 'curl %s\n' "$*" >> "$STATE/log"
if [[ -e "$OPS/api.active" ]]; then
  echo 'curl: api.active was present during the check' >> "$STATE/log"
fi
if flock -n "$OPS/lifecycle.lock" true; then
  echo 'curl: lifecycle.lock was free during the check' >> "$STATE/log"
fi
fire curl
[[ "${!#}" = https://api.citizen.internal:8443/ready ]] || exit 2
# Still starting: refuse the connection this many more times.
left=$(cat "$STATE/starting" 2>/dev/null || echo 0)
if (( left > 0 )); then
  echo $((left - 1)) > "$STATE/starting"
  exit 7
fi
[[ -e "$STATE/civiscope-citizen-api.running" && ! -e "$STATE/not-ready" ]] || exit 22
if [[ -e "$STATE/ready-override.json" ]]; then
  cat "$STATE/ready-override.json"
  exit 0
fi
# Docker keeps the last value of a repeated name.
mode=$(sed -n 's/^HOSTED_ACCESS_MODE=//p' "$STATE/civiscope-citizen-api.env" | tail -n 1)
cat "$STATE/ready-${mode:-closed}.json"
""",
    "docker": r"""
printf 'docker %s\n' "$*" >> "$STATE/log"
case "$1" in
  image)
    fire docker-image
    grep -qxF "$3" "$STATE/images"
    ;;
  pull)
    [[ ! -e "$STATE/pull.fails" ]] || exit 1
    printf 'pulled %s with DOCKER_CONFIG=%s\n' "$2" "${DOCKER_CONFIG:-}" >> "$STATE/log"
    printf '%s\n' "$2" >> "$STATE/images"
    ;;
  inspect)
    fire docker-inspect
    [[ "${!#}" = civiscope-citizen-api && -e "$STATE/civiscope-citizen-api.running" ]] || exit 1
    cat "$STATE/container-override" 2>/dev/null || cat "$STATE/civiscope-citizen-api.image"
    ;;
  ps)
    fire docker-ps
    [[ ! -e "$STATE/ps.fails" ]] || exit 1
    if [[ -e "$STATE/civiscope-citizen-api.running" ]]; then
      echo 'civiscope-citizen-api|running|"python -m uvicorn civiscope_api.main:create_app"'
    fi
    if [[ -e "$STATE/civiscope-citizen-worker.running" ]]; then
      echo 'civiscope-citizen-worker|running|"python -m civiscope_api.worker"'
    fi
    cat "$STATE/containers" 2>/dev/null || true
    ;;
  *) exit 2 ;;
esac
""",
    # Only the script touches: the stubs and injected events write files with ": >".
    "touch": r"""
fire touch
exec /usr/bin/touch "$@"
""",
    "sleep": "\nexit 0\n",
    "timeout": '\nshift\nexec "$@"\n',
}
# The startup script copies the units to /etc/systemd/system: only recorded here.
BOOT_STUBS = {"install": '\nprintf \'install %s\\n\' "$*" >> "$STATE/log"\n'}

# util-linux flock where it's installed (CI and the VM). Otherwise the same flock(2) lock, for
# runs on a Mac: a number locks the open file the caller passed down, a path runs the command
# under the lock.
FLOCK = r"""#!/usr/bin/env python3
import fcntl, os, subprocess, sys
args = sys.argv[1:]
flags = fcntl.LOCK_EX
while args and args[0].startswith("-"):
    option = args.pop(0)
    if option == "-n":
        flags |= fcntl.LOCK_NB
    elif option != "-x":
        sys.exit(64)
target = args.pop(0)
fd = int(target) if target.isdigit() else os.open(target, os.O_RDONLY | os.O_CREAT, 0o600)
try:
    fcntl.flock(fd, flags)
except BlockingIOError:
    sys.exit(1)
sys.exit(subprocess.call(args) if args else 0)
"""

# Files of the stubbed VM that don't survive a reboot.
TRANSIENT = ("on-", "count-", "containers", "show.fails", "ps.fails", "not-ready", "ready-override")


def readiness(mode: str) -> str:
    """/ready as the API renders it for this mode (the model is the same in C's image)."""
    model = ReadinessResponse(
        status="ready",
        check="readiness",
        checks={"database": "ok", "environment": "ok"},
        access_mode=mode,
        collection="none",
    )
    return JSONResponse(jsonable_encoder(model, exclude_none=True)).body.decode()


def write_stubs(directory: Path, stubs: dict[str, str]) -> Path:
    directory.mkdir()
    for name, body in stubs.items():
        path = directory / name
        path.write_text(FIRE + body)
        path.chmod(0o755)
    return directory


@pytest.fixture(scope="module")
def boot_block(tmp_path_factory) -> str:
    """The part of postgres-startup-citizen.sh that restarts the services on every boot."""
    out = tmp_path_factory.mktemp("prepared") / "vm"
    subprocess.run(
        ["bash", "deploy/google-cloud/citizen/prepare-vm.sh", PROJECT, str(out), "HEAD"],
        cwd=REPO,
        check=True,
        capture_output=True,
    )
    startup = (out / "postgres-startup-citizen.sh").read_text()
    marker = "# COS recreates /etc on boot."
    assert startup.count(marker) == 1
    return startup[startup.index(marker) :]


class Vm:
    """The operations directory after D1 step 1: the D1 API serving, C's files saved."""

    def __init__(self, base: Path, boot_block: str):
        self.ops = base / "operations"
        self.state = base / "state"
        self.ops.mkdir()
        self.state.mkdir()
        (self.ops / "identity").mkdir()
        identity = self.ops / "identity/install-identity.sh"
        identity.write_text('printf \'install-identity %s\\n\' "$*" >> "$STATE/log"\n')
        shutil.copy(SCRIPT, self.ops / "restore-c-api.sh")
        self.write("c-images.env", f"API_IMAGE={C_IMAGE}\n")
        self.write("c-api-read.env", C_PROFILE)
        self.write("images.env", f"API_IMAGE={D1_IMAGE}\n")
        self.write("api.env", D1_PROFILE)
        (self.ops / "api.active").touch()
        (self.state / "log").touch()
        (self.state / "images").write_text(f"{C_IMAGE}\n{D1_IMAGE}\n")
        (self.state / "d1-image").write_text(D1_IMAGE)
        for mode in ("closed", "read_only", "read_write"):
            (self.state / f"ready-{mode}.json").write_text(readiness(mode))
        self.boot_script = base / "boot.sh"
        self.boot_script.write_text(f'set -euo pipefail\noperations="$1"\n{boot_block}')
        bin_dir = write_stubs(base / "bin", STUBS)
        if shutil.which("flock") is None:
            (bin_dir / "flock").write_text(FLOCK)
            (bin_dir / "flock").chmod(0o755)
        boot_bin = write_stubs(base / "boot-bin", BOOT_STUBS)
        path = os.environ["PATH"]
        common = {"OPS": str(self.ops), "STATE": str(self.state)}
        self.env = {**os.environ, **common, "PATH": f"{bin_dir}:{path}"}
        self.boot_env = {**os.environ, **common, "PATH": f"{boot_bin}:{bin_dir}:{path}"}
        # The D1 API is serving.
        subprocess.run(["systemctl", "start", API], env=self.env, check=True)

    def write(self, name: str, text: str):
        (self.ops / name).write_text(text)
        (self.ops / name).chmod(0o600)

    def on(self, event: str, call: int, script: str):
        """Runs the shell script right before the given call of the event."""
        (self.state / f"on-{event}-{call}").write_text(script)

    def calls(self, event: str) -> int:
        path = self.state / f"count-{event}"
        return int(path.read_text()) if path.exists() else 0

    def rollback(self, image: str = C_IMAGE) -> subprocess.CompletedProcess:
        for path in self.state.glob("count-*"):
            path.unlink()
        self.state.joinpath("log").write_text("")
        return subprocess.run(
            ["bash", str(self.ops / "restore-c-api.sh"), image],
            env=self.env,
            capture_output=True,
            text=True,
        )

    def reboot(self):
        """Everything stops, then the startup script runs. The disks and pulled images stay."""
        for path in self.state.iterdir():
            if path.name.startswith(TRANSIENT) or path.suffix in (".running", ".show"):
                path.unlink()
        self.state.joinpath("log").write_text("")
        boot = ["bash", str(self.boot_script), str(self.ops)]
        subprocess.run(boot, env=self.boot_env, check=True)

    def running(self, unit: str) -> bool:
        return (self.state / f"{unit}.running").exists()

    def api_image(self) -> str:
        return (self.state / f"{API}.image").read_text().strip()

    def api_profile(self) -> str:
        return (self.state / f"{API}.env").read_text()

    def log(self) -> str:
        return (self.state / "log").read_text()

    def d1_files_untouched(self) -> bool:
        images = (self.ops / "images.env").read_text() == f"API_IMAGE={D1_IMAGE}\n"
        return images and (self.ops / "api.env").read_text() == D1_PROFILE


@pytest.fixture
def vm(tmp_path, boot_block) -> Vm:
    return Vm(tmp_path, boot_block)


def assert_rolled_back(vm: Vm, result: subprocess.CompletedProcess):
    assert result.returncode == 0, result.stderr
    assert f"Rolled back: the API runs {C_IMAGE} in read_only mode" in result.stdout
    assert (vm.ops / "api.active").exists()
    assert not (vm.ops / "worker.active").exists()
    assert (vm.ops / "images.env").read_text() == f"API_IMAGE={C_IMAGE}\n"
    assert (vm.ops / "api.env").read_text() == C_PROFILE
    assert vm.api_image() == C_IMAGE
    assert vm.api_profile() == C_PROFILE
    assert not vm.running(WORKER)
    log = vm.log()
    assert "api.active was present" not in log
    assert "lifecycle.lock was free" not in log


def assert_failed(vm: Vm, result: subprocess.CompletedProcess, message: str):
    """A failed rollback says why and what the next boot does, then the boot does exactly that."""
    assert result.returncode == 1, result.stdout
    assert "Rolled back" not in result.stdout
    assert f"ROLLBACK FAILED: {message}" in result.stderr
    assert "api.active is absent: the next boot leaves the API stopped." in result.stderr
    assert not (vm.ops / "api.active").exists()
    worker_marker = (vm.ops / "worker.active").exists()
    if worker_marker:
        assert "worker.active is PRESENT: the next boot starts the worker." in result.stderr
    else:
        assert "worker.active is absent: the next boot leaves the worker stopped too." in (
            result.stderr
        )

    vm.reboot()
    assert f"{API}.service" not in vm.log()
    assert "install-identity" not in vm.log()
    assert not vm.running(API)
    assert vm.running(WORKER) == worker_marker
    assert (f"systemctl start --no-block {WORKER}.service" in vm.log()) == worker_marker


def test_the_script_reads_what_the_api_answers():
    body = readiness("read_only")
    for pair in ('"status":"ready"', '"access_mode":"read_only"', '"collection":"none"'):
        assert pair in body
        assert pair in SCRIPT.read_text()


def test_rollback_restores_c_read_only_and_the_next_boot_keeps_it(vm):
    assert vm.api_image() == D1_IMAGE
    result = vm.rollback()
    assert_rolled_back(vm, result)
    assert oct((vm.ops / "api.env").stat().st_mode & 0o777) == "0o600"
    log = vm.log()
    assert log.index(f"systemctl restart {API}") < log.index("curl ")
    # The worker is checked at the start, right before api.active and right after it.
    assert vm.calls("show-worker") == 3
    assert vm.calls("docker-ps") == 3
    assert vm.calls("touch") == 1

    vm.reboot()
    log = vm.log()
    assert f"systemctl start --no-block {API}.service" in log
    assert "install-identity" in log
    assert WORKER not in log
    assert vm.api_image() == C_IMAGE
    assert vm.api_profile() == C_PROFILE
    assert not vm.running(WORKER)


def test_an_installed_but_stopped_worker_unit_is_stopped(vm):
    (vm.state / f"{WORKER}.installed").touch()
    (vm.state / "containers").write_text(
        f'{WORKER}|exited|"python -m civiscope_api.worker"\nother|running|"nginx"\n'
    )
    assert_rolled_back(vm, vm.rollback())


def test_rollback_pulls_the_c_image_when_the_host_dropped_it(vm):
    (vm.state / "images").write_text(f"{D1_IMAGE}\n")
    assert_rolled_back(vm, vm.rollback())
    assert f"pulled {C_IMAGE} with DOCKER_CONFIG=/var/lib/civiscope/docker" in vm.log()


def test_rollback_waits_for_the_restarted_api(vm):
    (vm.state / "starting").write_text("5")
    assert_rolled_back(vm, vm.rollback())
    assert vm.calls("curl") == 6


def test_the_lock_is_released_when_the_script_ends(vm):
    assert_rolled_back(vm, vm.rollback())
    with open(vm.ops / "lifecycle.lock") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_a_worker_start_under_the_lock_cant_run_during_the_rollback(vm):
    # The runbook's D3 command, from a second session while the rollback waits for /ready.
    vm.on(
        "curl",
        1,
        'flock -n "$OPS/lifecycle.lock" bash -c \'systemctl start civiscope-citizen-worker '
        '&& : > "$OPS/worker.active"\' || echo "D3 refused: lock held" >> "$STATE/log"\n',
    )
    assert_rolled_back(vm, vm.rollback())
    assert "D3 refused: lock held" in vm.log()


def show(load: str, active: str, sub: str, pid: str) -> str:
    return f"LoadState={load}\nActiveState={active}\nSubState={sub}\nMainPID={pid}\n"


WORKER_UNIT_STATES = {
    "running": show("loaded", "active", "running", "4242"),
    "activating": show("loaded", "activating", "start", "4242"),
    "activating-pre": show("loaded", "activating", "start-pre", "0"),
    "auto-restart": show("loaded", "activating", "auto-restart", "0"),
    "deactivating": show("loaded", "deactivating", "stop-sigterm", "4242"),
    "reloading": show("loaded", "reloading", "reload", "4242"),
    "failed": show("loaded", "failed", "failed", "0"),
    "inactive-with-a-process": show("loaded", "inactive", "dead", "4242"),
    "masked": show("masked", "inactive", "dead", "0"),
    "missing-field": "LoadState=loaded\nActiveState=inactive\nSubState=dead\n",
    "repeated-field": show("loaded", "inactive", "dead", "0") + "ActiveState=active\n",
    "unknown-field": show("loaded", "inactive", "dead", "0") + "Result=success\n",
    "empty": "",
    "not-key-value": "inactive\n",
}


@pytest.mark.parametrize("state", WORKER_UNIT_STATES)
def test_a_worker_unit_not_positively_stopped_is_refused(vm, state):
    (vm.state / f"{WORKER}.show").write_text(WORKER_UNIT_STATES[state])
    result = vm.rollback()
    assert f"systemctl restart {API}" not in vm.log()
    assert vm.d1_files_untouched()
    assert_failed(vm, result, "the worker unit isn't positively stopped")


WORKER_CONTAINERS = {
    "running": f'{WORKER}|running|"python -m civiscope_api.worker"\n',
    "created": f'{WORKER}|created|"python -m civiscope_api.worker"\n',
    "restarting": f'{WORKER}|restarting|"python -m civiscope_api.worker"\n',
    "paused": f'{WORKER}|paused|"python -m civiscope_api.worker"\n',
    "removing": f'{WORKER}|removing|"python -m civiscope_api.worker"\n',
    "other-name": 'manual-run|running|"python -m civiscope_api.worker --once"\n',
}


@pytest.mark.parametrize("container", WORKER_CONTAINERS)
def test_a_worker_container_that_isnt_stopped_is_refused(vm, container):
    (vm.state / "containers").write_text(WORKER_CONTAINERS[container])
    result = vm.rollback()
    assert f"systemctl restart {API}" not in vm.log()
    assert vm.d1_files_untouched()
    assert_failed(vm, result, "worker container ")


def worker_marker(vm):
    (vm.ops / "worker.active").touch()


def worker_query_fails(vm):
    (vm.state / "show.fails").touch()


def container_query_fails(vm):
    (vm.state / "ps.fails").touch()


def save_the_write_profile(vm):
    vm.write("c-api-read.env", C_PROFILE.replace("read_only", "read_write"))


def repeat_the_access_mode(vm):
    vm.write("c-api-read.env", C_PROFILE + "HOSTED_ACCESS_MODE=read_write\n")


def open_registration(vm):
    vm.write("c-api-read.env", C_PROFILE + "HOSTED_REGISTRATION_ENABLED=true\n")


def lose_the_saved_files(vm):
    (vm.ops / "c-images.env").unlink()


def save_a_tag(vm):
    vm.write("c-images.env", f"API_IMAGE={REGISTRY[: -len('@sha256:')]}:latest\n")


def save_another_digest(vm):
    vm.write("c-images.env", f"API_IMAGE={D1_IMAGE}\n")


@pytest.mark.parametrize(
    ("break_it", "message"),
    [
        (worker_marker, "worker.active is present"),
        (worker_query_fails, "systemctl couldn't report the worker unit's state"),
        (container_query_fails, "docker couldn't list the containers"),
        (
            save_the_write_profile,
            "c-api-read.env doesn't set HOSTED_ACCESS_MODE=read_only exactly once",
        ),
        (
            repeat_the_access_mode,
            "c-api-read.env doesn't set HOSTED_ACCESS_MODE=read_only exactly once",
        ),
        (open_registration, "c-api-read.env opens registration"),
        (lose_the_saved_files, "c-images.env or "),
        (save_a_tag, "c-images.env doesn't hold one API digest"),
        (save_another_digest, f"c-images.env has {D1_IMAGE}, not the recorded C image {C_IMAGE}"),
    ],
)
def test_refused_before_anything_changes(vm, break_it, message):
    break_it(vm)
    result = vm.rollback()
    assert f"systemctl restart {API}" not in vm.log()
    assert vm.d1_files_untouched()
    assert_failed(vm, result, message)


def test_another_lifecycle_change_holding_the_lock_is_refused(vm):
    with open(vm.ops / "lifecycle.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = vm.rollback()
    assert vm.log() == ""
    assert vm.d1_files_untouched()
    assert_failed(vm, result, "another lifecycle change holds")


def test_a_saved_profile_changed_before_the_install_is_caught_before_the_restart(vm):
    # Between the first check of the saved files and their install.
    vm.on("docker-image", 1, 'sed -i.bak s/=read_only/=read_write/ "$OPS/c-api-read.env"\n')
    result = vm.rollback()
    assert vm.calls("docker-image") == 1
    assert f"systemctl restart {API}" not in vm.log()
    assert_failed(
        vm,
        result,
        "after installing: api.env doesn't set HOSTED_ACCESS_MODE=read_only exactly once",
    )


def test_a_failed_pull_changes_nothing(vm):
    (vm.state / "images").write_text(f"{D1_IMAGE}\n")
    (vm.state / "pull.fails").touch()
    result = vm.rollback()
    assert f"systemctl restart {API}" not in vm.log()
    assert vm.d1_files_untouched()
    assert_failed(vm, result, f"{C_IMAGE} isn't on this host and couldn't be pulled")


needs_permissions = pytest.mark.skipif(
    os.geteuid() == 0, reason="root ignores the read-only directory"
)


@needs_permissions
@pytest.mark.parametrize(
    ("event", "where"),
    [("docker-image", "installing C's files"), ("touch", "creating api.active")],
)
def test_an_unexpected_failure_is_reported_as_a_failed_rollback(vm, event, where):
    # The operations directory turns read-only right before the step.
    vm.on(event, 1, 'chmod 500 "$OPS"\n')
    try:
        result = vm.rollback()
    finally:
        vm.ops.chmod(0o700)
    assert vm.calls(event) == 1, where
    assert_failed(vm, result, "unexpected error at line ")


@needs_permissions
def test_a_marker_that_cant_be_removed_is_reported_as_present(vm):
    vm.ops.chmod(0o500)
    try:
        result = vm.rollback()
    finally:
        vm.ops.chmod(0o700)
    assert result.returncode == 1
    assert "ROLLBACK FAILED: unexpected error at line " in result.stderr
    assert "api.active could NOT be removed: the next boot starts the API." in result.stderr
    assert "api.active is absent" not in result.stderr
    assert (vm.ops / "api.active").exists()
    assert vm.log() == ""


def test_a_wrong_recorded_image_changes_nothing(vm):
    result = vm.rollback(D1_IMAGE)
    assert vm.d1_files_untouched()
    assert_failed(vm, result, f"c-images.env has {C_IMAGE}, not the recorded C image {D1_IMAGE}")


# A failure injected at each step after the D1 files were replaced: event, call, what happens
# right before that call, and the reason the script gives.
WORKER_STARTS = "systemctl start civiscope-citizen-worker\n"
WORKER_MARKER = ': > "$OPS/worker.active"\n'
WORKER_ACTIVATING = (
    'printf "LoadState=loaded\\nActiveState=activating\\nSubState=start\\nMainPID=4242\\n" '
    '> "$STATE/civiscope-citizen-worker.show"\n'
)
WORKER_CONTAINER = (
    "echo 'civiscope-citizen-worker|created|\"python -m civiscope_api.worker\"' "
    '>> "$STATE/containers"\n'
)
NOT_STOPPED = "the worker unit isn't positively stopped"
CREATED = "worker container civiscope-citizen-worker is created"
TRANSITIONS = {
    # The restart, and what the unit read.
    "restart-fails": (
        "systemctl-restart",
        1,
        ': > "$STATE/civiscope-citizen-api.fails"\n',
        "civiscope-citizen-api didn't restart",
    ),
    "api-env-changed-at-the-restart": (
        "systemctl-restart",
        1,
        'echo HOSTED_FIXTURE_COLLECTION=true >> "$OPS/api.env"\n',
        "images.env or api.env changed during the rollback",
    ),
    # Readiness.
    "never-ready": ("curl", 1, ': > "$STATE/not-ready"\n', "/ready didn't answer 200"),
    "answers-read-write": (
        "curl",
        1,
        'cp "$STATE/ready-read_write.json" "$STATE/ready-override.json"\n',
        f'/ready answered {readiness("read_write")}, without "access_mode":"read_only"',
    ),
    "answers-closed": (
        "curl",
        1,
        'cp "$STATE/ready-closed.json" "$STATE/ready-override.json"\n',
        f'/ready answered {readiness("closed")}, without "access_mode":"read_only"',
    ),
    "images-env-changed-during-readiness": (
        "curl",
        1,
        'echo "API_IMAGE=$(cat "$STATE/d1-image")" > "$OPS/images.env"\n',
        "images.env or api.env changed during the rollback",
    ),
    # H's counterexample: the marker appears while the script waits for /ready.
    "worker-marker-during-readiness": (
        "curl",
        1,
        WORKER_MARKER,
        "before api.active: worker.active is present",
    ),
    "worker-starts-during-readiness": (
        "curl",
        1,
        WORKER_STARTS,
        f"before api.active: {NOT_STOPPED}",
    ),
    "worker-activating-during-readiness": (
        "curl",
        1,
        WORKER_ACTIVATING,
        f"before api.active: {NOT_STOPPED}",
    ),
    "worker-container-during-readiness": (
        "curl",
        1,
        WORKER_CONTAINER,
        f"before api.active: {CREATED}",
    ),
    # The API container and unit after readiness.
    "another-image-running": (
        "docker-inspect",
        1,
        'cat "$STATE/d1-image" > "$STATE/container-override"\n',
        "the API container runs",
    ),
    "api-gone-before-inspect": (
        "docker-inspect",
        1,
        'rm "$STATE/civiscope-citizen-api.running"\n',
        "no civiscope-citizen-api container",
    ),
    "api-unit-stops": (
        "systemctl-is-active",
        1,
        'rm "$STATE/civiscope-citizen-api.running"\n',
        "civiscope-citizen-api isn't active",
    ),
    # The last worker check before api.active (the second query of each kind).
    "worker-query-fails-at-the-last-check": (
        "show-worker",
        2,
        ': > "$STATE/show.fails"\n',
        "before api.active: systemctl couldn't report",
    ),
    "worker-starts-at-the-last-check": (
        "show-worker",
        2,
        WORKER_STARTS,
        f"before api.active: {NOT_STOPPED}",
    ),
    "container-query-fails-at-the-last-check": (
        "docker-ps",
        2,
        ': > "$STATE/ps.fails"\n',
        "before api.active: docker couldn't list the containers",
    ),
    "worker-container-at-the-last-check": (
        "docker-ps",
        2,
        WORKER_CONTAINER,
        f"before api.active: {CREATED}",
    ),
    # Between the last check and api.active: the check right after takes the marker away again.
    "worker-marker-at-the-marker": (
        "touch",
        1,
        WORKER_MARKER,
        "after api.active: worker.active is present",
    ),
    "worker-starts-at-the-marker": ("touch", 1, WORKER_STARTS, f"after api.active: {NOT_STOPPED}"),
    "worker-container-at-the-marker": (
        "touch",
        1,
        WORKER_CONTAINER,
        f"after api.active: {CREATED}",
    ),
    "worker-query-fails-after-the-marker": (
        "show-worker",
        3,
        ': > "$STATE/show.fails"\n',
        "after api.active: systemctl couldn't report",
    ),
    "container-query-fails-after-the-marker": (
        "docker-ps",
        3,
        ': > "$STATE/ps.fails"\n',
        "after api.active: docker couldn't list the containers",
    ),
}


@pytest.mark.parametrize("transition", TRANSITIONS)
def test_a_failure_at_each_step_leaves_api_active_absent(vm, transition):
    event, call, script, message = TRANSITIONS[transition]
    vm.on(event, call, script)
    result = vm.rollback()
    assert vm.calls(event) >= call, "the injected failure never fired"
    assert f"systemctl restart {API}" in vm.log()
    assert_failed(vm, result, message)


def test_a_worker_marker_left_by_a_failed_rollback_starts_the_worker_at_boot(vm):
    # H's counterexample end to end: the marker appears during readiness, the rollback fails
    # and says the next boot starts the worker, and that boot starts the worker but not the API.
    vm.on("curl", 1, WORKER_MARKER)
    result = vm.rollback()
    assert "worker.active is PRESENT: the next boot starts the worker." in result.stderr
    assert_failed(vm, result, "before api.active: worker.active is present")
    assert vm.running(WORKER)
    assert not vm.running(API)


def test_usage():
    result = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True)
    assert result.returncode == 64
    assert "Usage" in result.stderr
