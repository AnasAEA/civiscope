"""The early D1 rollback (deploy/google-cloud/citizen/restore-c-api.sh) and the next boot after it.

The script runs against a temporary operations directory with systemctl, docker and curl stubbed.
The stubs act like the VM: starting the API unit runs the image in images.env with api.env, and
/ready answers with the access mode of the profile the API was started with. The reboot runs the
real startup block that prepare-vm.sh appends to postgres-startup-citizen.sh.
"""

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

STUBS = {
    "systemctl": r"""#!/bin/bash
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
    for unit in "${units[@]}"; do
      [[ ! -e "$STATE/$unit.fails" ]] || exit 1
      # What the unit runs: the image in images.env, with api.env for the API.
      sed -n 's/^API_IMAGE=//p' "$OPS/images.env" > "$STATE/$unit.image"
      if [[ "$unit" = civiscope-citizen-api ]]; then
        cp "$OPS/api.env" "$STATE/$unit.env"
      fi
      touch "$STATE/$unit.running"
    done
    ;;
  is-active) [[ -e "$STATE/${units[0]}.running" ]] ;;
  *) exit 2 ;;
esac
""",
    "curl": r"""#!/bin/bash
printf 'curl %s\n' "$*" >> "$STATE/log"
if [[ -e "$OPS/api.active" ]]; then
  echo 'curl: api.active was present during the check' >> "$STATE/log"
fi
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
    "docker": r"""#!/bin/bash
printf 'docker %s\n' "$*" >> "$STATE/log"
case "$1" in
  image) grep -qxF "$3" "$STATE/images" ;;
  pull)
    printf 'pulled %s with DOCKER_CONFIG=%s\n' "$2" "${DOCKER_CONFIG:-}" >> "$STATE/log"
    printf '%s\n' "$2" >> "$STATE/images"
    ;;
  inspect)
    [[ "${!#}" = civiscope-citizen-api && -e "$STATE/civiscope-citizen-api.running" ]] || exit 1
    cat "$STATE/container-override" 2>/dev/null || cat "$STATE/civiscope-citizen-api.image"
    ;;
  *) exit 2 ;;
esac
""",
    "sleep": "#!/bin/bash\nexit 0\n",
    "timeout": '#!/bin/bash\nshift\nexec "$@"\n',
}
# The startup script copies the units to /etc/systemd/system: only recorded here.
BOOT_STUBS = {"install": '#!/bin/bash\nprintf \'install %s\\n\' "$*" >> "$STATE/log"\n'}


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
        path.write_text(body)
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
        for mode in ("closed", "read_only", "read_write"):
            (self.state / f"ready-{mode}.json").write_text(readiness(mode))
        self.boot_script = base / "boot.sh"
        self.boot_script.write_text(f'set -euo pipefail\noperations="$1"\n{boot_block}')
        bin_dir = write_stubs(base / "bin", STUBS)
        boot_bin = write_stubs(base / "boot-bin", BOOT_STUBS)
        path = os.environ["PATH"]
        common = {"OPS": str(self.ops), "STATE": str(self.state)}
        self.env = {**os.environ, **common, "PATH": f"{bin_dir}:{path}"}
        self.boot_env = {**os.environ, **common, "PATH": f"{boot_bin}:{bin_dir}:{path}"}
        # The D1 API is serving.
        self.run_unit(API)

    def write(self, name: str, text: str):
        (self.ops / name).write_text(text)
        (self.ops / name).chmod(0o600)

    def run_unit(self, unit: str):
        subprocess.run(["systemctl", "start", unit], env=self.env, check=True)

    def rollback(self, image: str = C_IMAGE) -> subprocess.CompletedProcess:
        self.state.joinpath("log").write_text("")
        return subprocess.run(
            ["bash", str(self.ops / "restore-c-api.sh"), image],
            env=self.env,
            capture_output=True,
            text=True,
        )

    def reboot(self):
        """Everything stops, then the startup script runs. Pulled images stay on the disk."""
        for path in self.state.iterdir():
            if path.name.startswith("civiscope-citizen-"):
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


@pytest.fixture
def vm(tmp_path, boot_block) -> Vm:
    return Vm(tmp_path, boot_block)


def test_the_script_reads_what_the_api_answers():
    body = readiness("read_only")
    for pair in ('"status":"ready"', '"access_mode":"read_only"', '"collection":"none"'):
        assert pair in body
        assert pair in SCRIPT.read_text()


def test_rollback_restores_c_read_only_and_the_next_boot_keeps_it(vm):
    assert vm.api_image() == D1_IMAGE
    result = vm.rollback()
    assert result.returncode == 0, result.stderr
    assert f"Rolled back: the API runs {C_IMAGE} in read_only mode" in result.stdout

    assert (vm.ops / "images.env").read_text() == f"API_IMAGE={C_IMAGE}\n"
    assert (vm.ops / "api.env").read_text() == C_PROFILE
    assert oct((vm.ops / "api.env").stat().st_mode & 0o777) == "0o600"
    assert vm.api_image() == C_IMAGE
    assert vm.api_profile() == C_PROFILE
    assert not vm.running(WORKER)
    assert not (vm.ops / "worker.active").exists()
    # The marker came back only after the restart and the readiness check, never during them.
    log = vm.log()
    assert log.index(f"systemctl restart {API}") < log.index("curl ")
    assert "api.active was present" not in log
    assert (vm.ops / "api.active").exists()

    vm.reboot()
    log = vm.log()
    assert f"systemctl start --no-block {API}.service" in log
    assert "install-identity" in log
    assert WORKER not in log
    assert vm.api_image() == C_IMAGE
    assert vm.api_profile() == C_PROFILE
    assert "HOSTED_ACCESS_MODE=read_only" in vm.api_profile()
    assert not vm.running(WORKER)


def test_rollback_pulls_the_c_image_when_the_host_dropped_it(vm):
    (vm.state / "images").write_text(f"{D1_IMAGE}\n")
    result = vm.rollback()
    assert result.returncode == 0, result.stderr
    assert f"pulled {C_IMAGE} with DOCKER_CONFIG=/var/lib/civiscope/docker" in vm.log()
    assert vm.api_image() == C_IMAGE


def test_rollback_waits_for_the_restarted_api(vm):
    (vm.state / "starting").write_text("5")
    result = vm.rollback()
    assert result.returncode == 0, result.stderr
    assert vm.log().count("curl ") == 6
    assert (vm.ops / "api.active").exists()


def make_not_ready(vm):
    (vm.state / "not-ready").touch()


def answer_read_write(vm):
    (vm.state / "ready-override.json").write_text(readiness("read_write"))


def answer_closed(vm):
    (vm.state / "ready-override.json").write_text(readiness("closed"))


def run_another_image(vm):
    (vm.state / "container-override").write_text(f"{D1_IMAGE}\n")


def restart_fails(vm):
    (vm.state / f"{API}.fails").touch()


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


def worker_running(vm):
    vm.run_unit(WORKER)


@pytest.mark.parametrize(
    ("break_it", "message", "restarted"),
    [
        (make_not_ready, "/ready didn't answer 200 within a minute", True),
        (answer_read_write, 'without "access_mode":"read_only"', True),
        (answer_closed, 'without "access_mode":"read_only"', True),
        (run_another_image, f"the API container runs {D1_IMAGE}", True),
        (restart_fails, "civiscope-citizen-api didn't restart", True),
        (save_the_write_profile, "doesn't set HOSTED_ACCESS_MODE=read_only exactly once", False),
        (repeat_the_access_mode, "doesn't set HOSTED_ACCESS_MODE=read_only exactly once", False),
        (open_registration, "c-api-read.env opens registration", False),
        (lose_the_saved_files, "c-images.env or c-api-read.env is missing", False),
        (save_a_tag, "c-images.env doesn't hold one API digest", False),
        (worker_running, "the worker is running", False),
    ],
)
def test_a_failed_rollback_leaves_the_api_held_through_the_next_boot(
    vm, break_it, message, restarted
):
    break_it(vm)
    result = vm.rollback()
    assert result.returncode == 1
    assert "ROLLBACK FAILED" in result.stderr
    assert message in result.stderr
    assert "api.active stays absent" in result.stderr
    assert not (vm.ops / "api.active").exists()
    assert (f"systemctl restart {API}" in vm.log()) == restarted
    if not restarted:
        # Refused before anything changed: the D1 files are still in place.
        assert (vm.ops / "images.env").read_text() == f"API_IMAGE={D1_IMAGE}\n"
        assert (vm.ops / "api.env").read_text() == D1_PROFILE

    vm.reboot()
    assert API not in vm.log()
    assert "install-identity" not in vm.log()
    assert not vm.running(API)


def test_a_recorded_image_mismatch_changes_nothing(vm):
    result = vm.rollback(D1_IMAGE)
    assert result.returncode == 1
    assert f"not the recorded C image {D1_IMAGE}" in result.stderr
    assert (vm.ops / "images.env").read_text() == f"API_IMAGE={D1_IMAGE}\n"
    assert not (vm.ops / "api.active").exists()


def test_worker_active_is_refused(vm):
    (vm.ops / "worker.active").touch()
    result = vm.rollback()
    assert result.returncode == 1
    assert "worker.active is present" in result.stderr
    assert not (vm.ops / "api.active").exists()
    assert (vm.ops / "images.env").read_text() == f"API_IMAGE={D1_IMAGE}\n"


def test_usage():
    result = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True)
    assert result.returncode == 64
    assert "Usage" in result.stderr
