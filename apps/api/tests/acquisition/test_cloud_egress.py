"""cloud-egress.sh and cloud_state.py against gcloud output we write ourselves. Nothing here
talks to Google Cloud: a stand-in gcloud serves the JSON and records every change it is asked
for, so we can check what apply refuses and what it would create."""

import copy
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

LIVE_EGRESS = Path(__file__).resolve().parents[4] / "deploy/google-cloud/live-egress"
PROJECT = "civiscope-citizen-2026-test"
VPC_URL = f"https://www.googleapis.com/compute/v1/projects/{PROJECT}/global/networks/"
REGION_URL = f"https://www.googleapis.com/compute/v1/projects/{PROJECT}/regions/europe-west9"
SUBNET_URL = f"{REGION_URL}/subnetworks/citizen-vm"


def _load_checker():
    spec = importlib.util.spec_from_file_location("cloud_state", LIVE_EGRESS / "cloud_state.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cloud_state = _load_checker()
RANGES = cloud_state.load_ranges(LIVE_EGRESS / "fastly-ipv4.txt")


def firewall(name, direction, priority, *, allowed=None, denied=None, destinations=(), **extra):
    rule = {
        "name": name,
        "network": VPC_URL + extra.pop("vpc", "civiscope-citizen"),
        "direction": direction,
        "priority": priority,
        "disabled": False,
        "logConfig": {"enable": False},
        "targetTags": ["citizen-vm"],
        **({"allowed": allowed} if allowed else {}),
        **({"denied": denied} if denied else {}),
        **({"destinationRanges": list(destinations)} if destinations else {}),
    }
    rule.update(extra)
    return rule


def baseline() -> dict:
    """The project as it was read on 2026-11-30, minus identifiers we don't need."""
    rules = [
        firewall("citizen-google-https", "EGRESS", 900, allowed=[{"IPProtocol": "tcp",
                 "ports": ["443"]}], destinations=["199.36.153.8/30"]),
        firewall("citizen-iap", "INGRESS", 1000, allowed=[{"IPProtocol": "tcp", "ports": ["22"]}],
                 sourceRanges=["35.235.240.0/20"]),
        firewall("citizen-vm-egress-deny", "EGRESS", 1000, denied=[{"IPProtocol": "all"}],
                 destinations=["0.0.0.0/0"]),
        # The default network's rules are on another VPC and don't count.
        firewall("default-allow-ssh", "INGRESS", 65534, vpc="default", targetTags=[],
                 allowed=[{"IPProtocol": "tcp", "ports": ["22"]}], sourceRanges=["0.0.0.0/0"]),
    ]  # fmt: skip
    vm = {
        "name": "civiscope-citizen-api",
        "zone": f"https://www.googleapis.com/compute/v1/projects/{PROJECT}/zones/europe-west9-a",
        "canIpForward": False,
        "tags": {"items": ["citizen-vm"]},
        "serviceAccounts": [{"email": "vm-account", "scopes": []}],
        "networkInterfaces": [
            {
                "name": "nic0",
                "network": VPC_URL + "civiscope-citizen",
                "subnetwork": SUBNET_URL,
                "networkIP": "10.82.13.2",
                "stackType": "IPV4_ONLY",
            }
        ],
    }
    subnet = {
        "name": "citizen-vm",
        "network": VPC_URL + "civiscope-citizen",
        "region": REGION_URL,
        "ipCidrRange": "10.82.13.0/28",
        "stackType": "IPV4_ONLY",
        "privateIpGoogleAccess": True,
    }
    effective = {"firewalls": [rule for rule in rules if "civiscope-citizen" in rule["network"]]}
    return {
        "instances": [vm],
        "subnet": subnet,
        "firewalls": rules,
        "routers": [],
        "effective": effective,
    }


def our_rule() -> dict:
    return firewall(
        "citizen-worker-cdn-https",
        "EGRESS",
        900,
        allowed=[{"IPProtocol": "tcp", "ports": ["443"]}],
        destinations=RANGES,
        logConfig={"enable": True, "metadata": "EXCLUDE_ALL_METADATA"},
    )


def our_router(with_nat=True) -> dict:
    router = {
        "name": "citizen-egress-router",
        "network": VPC_URL + "civiscope-citizen",
        "region": REGION_URL,
    }
    if with_nat:
        router["nats"] = [
            {
                "name": "citizen-egress-nat",
                "sourceSubnetworkIpRangesToNat": "LIST_OF_SUBNETWORKS",
                "subnetworks": [{"name": SUBNET_URL, "sourceIpRangesToNat": ["ALL_IP_RANGES"]}],
                "natIpAllocateOption": "AUTO_ONLY",
                "minPortsPerVm": 64,
                "logConfig": {"enable": True, "filter": "ERRORS_ONLY"},
                "endpointTypes": ["ENDPOINT_TYPE_VM"],
            }
        ]
    return router


def applied() -> dict:
    state = baseline()
    state["firewalls"].append(our_rule())
    state["effective"]["firewalls"].append(our_rule())
    state["routers"] = [our_router()]
    return state


def closed() -> dict:
    state = baseline()
    state["routers"] = [our_router()]
    return state


def write(directory: Path, state: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for name, value in state.items():
        (directory / f"{name}.json").write_text(json.dumps(value))
    # What cloud-egress.sh writes once every read succeeded.
    (directory / "complete").write_text(" ".join(cloud_state.READS) + "\n")
    return directory


def check(tmp_path, state, *wanted):
    directory = write(tmp_path / "state", state)
    return cloud_state.main([str(directory), str(LIVE_EGRESS / "fastly-ipv4.txt"), *wanted])


@pytest.mark.parametrize(
    ("build", "name"), [(baseline, "baseline"), (applied, "applied"), (closed, "closed")]
)
def test_each_known_state_is_recognised_and_only_that_one(tmp_path, capsys, build, name):
    for state in cloud_state.STATES:
        assert check(tmp_path, build(), state) == (0 if state == name else 1)
    assert check(tmp_path, build()) == 0
    assert f"state: {name}" in capsys.readouterr().out


def changed(build, edit):
    state = build()
    edit(state)
    return state


def rule_named(state, name):
    return next(rule for rule in state["firewalls"] if rule["name"] == name)


def edit_ours(**fields):
    def edit(state):
        for listing in (state["firewalls"], state["effective"]["firewalls"]):
            rule = next(rule for rule in listing if rule["name"] == "citizen-worker-cdn-https")
            rule.update(copy.deepcopy(fields))

    return edit


# The review asked for this: an existing resource that differs from what we would create, or
# anything else that could let the VM out, must stop apply before it changes anything.
DIFFERS = {
    "our rule at another priority": (applied, edit_ours(priority=800)),
    "our rule wider than the CDN": (applied, edit_ours(destinationRanges=[*RANGES, "0.0.0.0/0"])),
    "our rule for every instance": (applied, edit_ours(targetTags=[])),
    "our rule on another port": (
        applied,
        edit_ours(allowed=[{"IPProtocol": "tcp", "ports": ["443", "80"]}]),
    ),
    "our rule without logging": (applied, edit_ours(logConfig={"enable": False})),
    "our rule disabled": (applied, edit_ours(disabled=True)),
    "deny-all disabled": (
        baseline,
        lambda state: rule_named(state, "citizen-vm-egress-deny").update(disabled=True),
    ),
    "deny-all below another allow": (
        baseline,
        lambda state: rule_named(state, "citizen-vm-egress-deny").update(priority=65000),
    ),
    "deny-all missing": (
        baseline,
        lambda state: state["firewalls"].remove(rule_named(state, "citizen-vm-egress-deny")),
    ),
    "Google rule widened": (
        baseline,
        lambda state: rule_named(state, "citizen-google-https").update(
            destinationRanges=["0.0.0.0/0"]
        ),
    ),
    "another egress allow for every instance": (
        baseline,
        lambda state: state["firewalls"].append(
            firewall(
                "allow-all-out",
                "EGRESS",
                500,
                targetTags=[],
                allowed=[{"IPProtocol": "all"}],
                destinations=["0.0.0.0/0"],
            )
        ),
    ),  # fmt: skip
    "another egress allow for the VM's service account": (
        baseline,
        lambda state: state["firewalls"].append(
            firewall(
                "by-account",
                "EGRESS",
                100,
                targetTags=[],
                targetServiceAccounts=["vm-account"],
                allowed=[{"IPProtocol": "tcp", "ports": ["80"]}],
                destinations=["0.0.0.0/0"],
            )
        ),
    ),  # fmt: skip
    "an allow only the effective listing shows": (
        baseline,
        lambda state: state["effective"]["firewalls"].append(
            firewall(
                "seen-by-the-vm",
                "EGRESS",
                10,
                allowed=[{"IPProtocol": "all"}],
                destinations=["0.0.0.0/0"],
            )
        ),
    ),  # fmt: skip
    "a hierarchical policy allowing egress": (
        baseline,
        lambda state: state["effective"].update(
            firewallPolicys=[
                {
                    "name": "org-policy",
                    "type": "HIERARCHY",
                    "rules": [
                        {
                            "action": "allow",
                            "direction": "EGRESS",
                            "priority": 10,
                            "match": {"destIpRanges": ["0.0.0.0/0"]},
                        },
                        {"action": "goto_next", "direction": "EGRESS", "priority": 2147483645},
                    ],
                }
            ]
        ),
    ),  # fmt: skip
    "a network policy with an unknown action": (
        baseline,
        lambda state: state["effective"].update(
            firewallPolicys=[
                {
                    "name": "net-policy",
                    "type": "NETWORK",
                    "rules": [
                        {
                            "action": "apply_security_profile_group",
                            "direction": "INGRESS",
                            "priority": 5,
                        },
                    ],
                }
            ]
        ),
    ),  # fmt: skip
    "NAT for every subnet": (
        closed,
        lambda state: state["routers"][0]["nats"][0].update(
            sourceSubnetworkIpRangesToNat="ALL_SUBNETWORKS_ALL_IP_RANGES", subnetworks=[]
        ),
    ),
    "NAT with fixed addresses": (
        closed,
        lambda state: state["routers"][0]["nats"][0].update(
            natIpAllocateOption="MANUAL_ONLY", natIps=["projects/x/addresses/y"]
        ),
    ),
    "NAT with its own rules": (
        closed,
        lambda state: state["routers"][0]["nats"][0].update(rules=[{"ruleNumber": 1}]),
    ),
    "a second NAT on our router": (
        closed,
        lambda state: state["routers"][0]["nats"].append(
            {**state["routers"][0]["nats"][0], "name": "someone-else"}
        ),
    ),
    "another router on the VPC": (
        baseline,
        lambda state: state["routers"].append(
            {
                "name": "other-router",
                "network": VPC_URL + "civiscope-citizen",
                "region": REGION_URL,
                "nats": [],
            }
        ),
    ),  # fmt: skip
    "our router with BGP peers": (
        closed,
        lambda state: state["routers"][0].update(bgpPeers=[{"name": "peer"}]),
    ),
    "another instance under the tag": (
        baseline,
        lambda state: state["instances"].append(
            {"name": "other", "tags": {"items": ["citizen-vm"]}, "networkInterfaces": []}
        ),
    ),
    "another instance in the subnet": (
        baseline,
        lambda state: state["instances"].append(
            {
                "name": "other",
                "networkInterfaces": [
                    {"network": VPC_URL + "civiscope-citizen", "subnetwork": SUBNET_URL}
                ],
            }
        ),
    ),  # fmt: skip
    "the VM with an external address": (
        baseline,
        lambda state: state["instances"][0]["networkInterfaces"][0].update(
            accessConfigs=[{"natIP": "203.0.113.9"}]
        ),
    ),
    "the VM dual-stack": (
        baseline,
        lambda state: state["instances"][0]["networkInterfaces"][0].update(stackType="IPV4_IPV6"),
    ),
    "the VM missing": (baseline, lambda state: state.update(instances=[])),
    "the subnet changed": (
        baseline,
        lambda state: state["subnet"].update(ipCidrRange="10.82.13.0/24"),
    ),
}


@pytest.mark.parametrize("case", DIFFERS)
def test_a_difference_is_a_problem_in_every_state(tmp_path, capsys, case):
    build, edit = DIFFERS[case]
    state = changed(build, edit)
    assert check(tmp_path, state) == 1
    for name in cloud_state.STATES:
        assert check(tmp_path, state, name) == 1
    assert "problem:" in capsys.readouterr().out


def test_a_partial_apply_can_be_finished(tmp_path):
    # The router exists, the NAT and the rule don't: apply may create the rest.
    state = baseline()
    state["routers"] = [our_router(with_nat=False)]
    assert check(tmp_path, state) == 0


# The shell glue, with a stand-in gcloud.

FAKE_GCLOUD = r"""#!/usr/bin/env python3
import json, os, shutil, sys
from pathlib import Path

state = Path(os.environ["FAKE_STATE"])
args = [a for a in sys.argv[1:] if not a.startswith("--project=") and a != "--quiet"]
words = [a for a in args if not a.startswith("--")]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(" ".join(words) + "\n")
fmt = next((a.split("=", 1)[1] for a in args if a.startswith("--format=")), "")
read = lambda name: json.loads((state / f"{name}.json").read_text())
# FAKE_BREAK=<read>:<how> breaks one read, the way gcloud can.
broken, _, how = os.environ.get("FAKE_BREAK", "").partition(":")
key = {
    ("compute", "instances", "list"): "zone" if fmt.startswith("value(") else "instances",
    ("compute", "networks", "subnets"): "subnet",
    ("compute", "firewall-rules", "list"): "firewalls",
    ("compute", "routers", "list"): "routers",
    ("compute", "instances", "network-interfaces"): "effective",
}.get(tuple(words[:3]))
if key and key == broken:
    normal = {"zone": "europe-west9-a", "subnet": "{}", "effective": "{}"}.get(key, "[]")
    if key not in ("zone",):
        normal = json.dumps(read(key))
    if how == "fail":
        sys.exit("ERROR: (gcloud) PERMISSION_DENIED: the caller does not have permission")
    if how == "fail-after-output":
        print(normal)
        sys.exit(1)
    if how == "warning":
        print("[]" if key != "zone" else "")
        warning = "WARNING: Some requests did not succeed:\n - europe-west9-b: unavailable"
        print(warning, file=sys.stderr)
        sys.exit(0)
    if how == "error-line":
        print(normal)
        print("ERROR: (gcloud.compute) one page of results could not be read", file=sys.stderr)
        sys.exit(0)
    if how == "empty":
        sys.exit(0)
    if how == "truncated":
        print(normal[: len(normal) // 2])
        sys.exit(0)
    if how == "wrong-type":
        print("{}" if normal.startswith("[") else "[]")
        sys.exit(0)
    if how == "empty-listing":
        print({"effective": '{"firewalls": [], "firewallPolicys": []}', "zone": ""}.get(key, "[]"))
        sys.exit(0)
    if how == "two-zones":
        print("europe-west9-a\neurope-west9-b")
        sys.exit(0)
    sys.exit(f"fake gcloud: unknown break {how}")
if "create" in words:
    after = os.environ.get("FAKE_AFTER_CREATE")
    if after and words[:2] == ["compute", "firewall-rules"]:
        for item in Path(after).iterdir():
            shutil.copy(item, state / item.name)
    sys.exit(0)
if "delete" in words:
    # Deletes are real here: the resource goes, or gcloud says it was not found.
    kinds = {"firewall-rules": "rule", "routers": "router"}
    kind = "nat" if words[2] == "nats" else kinds[words[1]]
    name = words[-1]
    if os.environ.get("FAKE_DELETE_FAIL") == kind:
        sys.exit("ERROR: (gcloud) PERMISSION_DENIED: the caller does not have permission")
    firewalls, routers, effective = read("firewalls"), read("routers"), read("effective")
    if kind == "rule":
        found = any(r["name"] == name for r in firewalls)
        firewalls = [r for r in firewalls if r["name"] != name]
        effective["firewalls"] = [r for r in effective["firewalls"] if r["name"] != name]
    elif kind == "nat":
        found = any(n["name"] == name for r in routers for n in r.get("nats", []))
        for router in routers:
            router["nats"] = [n for n in router.get("nats", []) if n["name"] != name]
            if not router["nats"]:
                router.pop("nats")
    else:
        found = any(r["name"] == name for r in routers)
        if any(r.get("nats") for r in routers if r["name"] == name):
            sys.exit("ERROR: (gcloud) the router still has a NAT")
        routers = [r for r in routers if r["name"] != name]
    if not found:
        sys.exit(f"ERROR: (gcloud) Could not fetch resource: '{name}' was not found")
    for key, value in (("firewalls", firewalls), ("routers", routers), ("effective", effective)):
        (state / f"{key}.json").write_text(json.dumps(value))
    sys.exit(0)
if words[:3] == ["compute", "instances", "list"]:
    if fmt.startswith("value("):
        names = [i for i in read("instances") if f"name={i['name']}" in " ".join(args)]
        print("\n".join(i["zone"].rsplit("/", 1)[-1] for i in names))
    else:
        print(json.dumps(read("instances")))
elif words[:3] == ["compute", "networks", "subnets"]:
    print(json.dumps(read("subnet")))
elif words[:3] == ["compute", "firewall-rules", "list"]:
    print(json.dumps(read("firewalls")))
elif words[:3] == ["compute", "firewall-rules", "describe"]:
    sys.exit(0 if any(r["name"] == words[3] for r in read("firewalls")) else 1)
elif words[:3] == ["compute", "routers", "list"]:
    print(json.dumps(read("routers")))
elif words[:3] == ["compute", "routers", "describe"]:
    sys.exit(0 if any(r["name"] == words[3] for r in read("routers")) else 1)
elif words[:4] == ["compute", "routers", "nats", "describe"]:
    nats = [n["name"] for r in read("routers") for n in r.get("nats", [])]
    sys.exit(0 if words[4] in nats else 1)
elif words[:4] == ["compute", "instances", "network-interfaces", "get-effective-firewalls"]:
    print(json.dumps(read("effective")))
else:
    sys.exit(f"fake gcloud doesn't know: {words}")
"""


def run_script(tmp_path, state, action, after_create=None, broken=None, delete_fails=None):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gcloud = bin_dir / "gcloud"
    gcloud.write_text(FAKE_GCLOUD.replace("/usr/bin/env python3", sys.executable, 1))
    gcloud.chmod(0o755)
    live = write(tmp_path / "live", state)
    log = tmp_path / "gcloud.log"
    log.write_text("")
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FAKE_STATE": str(live),
        "FAKE_LOG": str(log),
    }
    if after_create is not None:
        env["FAKE_AFTER_CREATE"] = str(write(tmp_path / "after", after_create))
    if broken is not None:
        env["FAKE_BREAK"] = broken
    if delete_fails is not None:
        env["FAKE_DELETE_FAIL"] = delete_fails
    args = [action, PROJECT] + (["--confirm", PROJECT] if action != "status" else [])
    done = subprocess.run(
        ["bash", str(LIVE_EGRESS / "cloud-egress.sh"), *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    changes = [line for line in log.read_text().splitlines() if " create" in f" {line}"
               or " delete" in f" {line}"]  # fmt: skip
    return done, changes


def test_apply_from_the_baseline_creates_router_nat_and_rule_in_order(tmp_path):
    done, changes = run_script(tmp_path, baseline(), "apply", after_create=applied())
    assert done.returncode == 0, done.stdout + done.stderr
    assert [" ".join(line.split()[:3]) for line in changes] == [
        "compute routers create",
        "compute routers nats",
        "compute firewall-rules create",
    ]


def test_apply_on_an_applied_project_changes_nothing(tmp_path):
    done, changes = run_script(tmp_path, applied(), "apply")
    assert done.returncode == 0, done.stdout + done.stderr
    assert changes == []


@pytest.mark.parametrize(
    "case",
    [
        "our rule wider than the CDN",
        "NAT for every subnet",
        "a hierarchical policy allowing egress",
    ],
)
def test_apply_refuses_before_changing_anything(tmp_path, case):
    build, edit = DIFFERS[case]
    done, changes = run_script(tmp_path, changed(build, edit), "apply")
    assert done.returncode == 1 and "refusing to apply" in done.stderr
    assert changes == []


def test_apply_deletes_its_rule_when_the_result_is_not_exact(tmp_path):
    # Something else shows up between the first read and the last one.
    after = changed(applied, DIFFERS["another router on the VPC"][1])
    done, changes = run_script(tmp_path, closed(), "apply", after_create=after)
    assert done.returncode == 1
    assert changes == [
        "compute firewall-rules create citizen-worker-cdn-https",
        "compute firewall-rules delete citizen-worker-cdn-https",
    ]


def test_close_deletes_the_rule_without_waiting_for_the_checks(tmp_path):
    state = changed(applied, DIFFERS["another router on the VPC"][1])
    _, changes = run_script(tmp_path, state, "close")
    assert changes == ["compute firewall-rules delete citizen-worker-cdn-https"]


def test_close_ends_in_the_closed_state(tmp_path):
    done, _ = run_script(tmp_path, applied(), "close")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "state: closed" in done.stdout


def test_close_with_the_rule_already_gone_is_fine(tmp_path):
    done, _ = run_script(tmp_path, closed(), "close")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "already absent" in done.stdout and "state: closed" in done.stdout


@pytest.mark.parametrize("action", ["close", "remove"])
def test_a_failed_rule_delete_is_never_taken_for_absent(tmp_path, action):
    """Before, close and remove asked `describe` first and took any failure for "absent", so a
    permission or API error skipped the delete and left the rule open."""
    done, _ = run_script(tmp_path, applied(), action, delete_fails="rule")
    assert done.returncode == 1
    assert "may still" in done.stderr


def test_remove_goes_back_to_the_baseline_in_order(tmp_path):
    done, changes = run_script(tmp_path, applied(), "remove")
    assert done.returncode == 0, done.stdout + done.stderr
    assert [line.split()[1] + " " + line.split()[2] for line in changes] == [
        "firewall-rules delete",
        "routers nats",
        "routers delete",
    ]
    assert "state: baseline" in done.stdout


def test_remove_never_deletes_the_router_while_the_nat_may_be_there(tmp_path):
    done, changes = run_script(tmp_path, applied(), "remove", delete_fails="nat")
    assert done.returncode == 1 and "remove stopped at the NAT" in done.stderr
    assert not any(line.startswith("compute routers delete") for line in changes)


def test_status_reads_only(tmp_path):
    done, changes = run_script(tmp_path, applied(), "status")
    assert done.returncode == 0 and "state: applied" in done.stdout
    assert changes == []


# Each read, broken each way gcloud can break it. Routers can legitimately be empty, so an empty
# listing proves nothing there; the other reads have something that is always in them.
BREAKS = [
    f"{read}:{how}"
    for read in ("instances", "subnet", "firewalls", "routers", "zone", "effective")
    for how in ("fail", "fail-after-output", "warning", "error-line", "empty", "truncated",
                "wrong-type", "empty-listing")
    if not (read == "routers" and how == "empty-listing")
    and not (read == "zone" and how in ("truncated", "wrong-type"))
] + ["zone:two-zones"]  # fmt: skip


@pytest.mark.parametrize("broken", BREAKS)
@pytest.mark.parametrize("build", [baseline, closed])
def test_a_failed_or_malformed_read_changes_nothing(tmp_path, build, broken):
    """Review counterexample: with the reads inside `if ! report=$(check)`, errexit was off and a
    failed read left an empty file that read as "absent", so apply created router, NAT and rule
    on a picture it never had."""
    done, changes = run_script(tmp_path, build(), "apply", after_create=applied(), broken=broken)
    assert done.returncode != 0, done.stdout + done.stderr
    assert changes == []
    assert "refusing to apply" in done.stderr


@pytest.mark.parametrize("broken", ["routers:fail", "effective:empty", "subnet:truncated"])
def test_status_says_when_it_cannot_tell(tmp_path, broken):
    done, changes = run_script(tmp_path, applied(), "status", broken=broken)
    assert done.returncode != 0 and changes == []
    assert "state: applied" not in done.stdout


@pytest.mark.parametrize(
    "files",
    [
        {"complete": None},
        {"complete": "instances subnet firewalls"},
        {"routers.json": ""},
        {"effective.json": '{"firewalls": []}'},
        {"instances.json": "[1, 2]"},
        {"subnet.json": '{"name": "other"}'},
    ],
)
def test_cloud_state_refuses_an_incomplete_inventory(tmp_path, capsys, files):
    directory = write(tmp_path / "state", baseline())
    for name, text in files.items():
        if text is None:
            (directory / name).unlink()
        else:
            (directory / name).write_text(text)
    assert cloud_state.main([str(directory), str(LIVE_EGRESS / "fastly-ipv4.txt")]) == 2
    output = capsys.readouterr().out
    assert "inventory incomplete" in output and "state: unknown" in output
