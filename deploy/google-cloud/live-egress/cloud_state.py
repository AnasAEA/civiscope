"""Checks the citizen project's network against what cloud-egress.sh expects, from gcloud JSON.

cloud-egress.sh saves the read-only gcloud output in a directory and runs:

    python3 cloud_state.py <dir> <fastly-ipv4.txt> [baseline|applied|closed]

With a state, it exits 0 only if the project is exactly in that state, with no problem. Without
one, it prints the state and every problem, and exits 0 only if there is no problem. Standard
library only, so it runs wherever gcloud does.

It decides nothing on a partial picture. cloud-egress.sh writes `complete` only once every read
exited 0 without a warning, and each file must then hold the JSON type gcloud returns for it,
with the effective listing naming the VM's own deny-all rule. Anything else is "inventory
incomplete", exit 2, and apply changes nothing.

The states share one set of checks. The VM is the only instance with the citizen-vm tag or in
the citizen-vm subnet, with no external or IPv6 address. The deny-all egress rule and the Google
VIP rule are exactly as recorded. No other enabled egress allow rule reaches the VM, and no
hierarchical or network firewall policy has an egress allow rule for it (those are evaluated
before or after the VPC rules and could open what the deny-all closes). No other Cloud Router
sits on the VPC. The states differ only in our three resources:

* baseline: no router, NAT or rule of ours (before apply, after remove);
* applied: router, NAT scoped to the citizen-vm subnet, and the allow rule, each exactly as
  cloud-egress.sh creates them;
* closed: router and NAT as above, no allow rule.

A resource of ours that exists but differs is a problem in every state: apply refuses to touch
it, and the operator fixes or removes it by hand.
"""

from __future__ import annotations

import ipaddress
import json
import sys
from pathlib import Path

PROJECT_PREFIX = "civiscope-citizen-"
REGION = "europe-west9"
VPC = "civiscope-citizen"
SUBNET = "citizen-vm"
SUBNET_RANGE = "10.82.13.0/28"
TAG = "citizen-vm"
VM = "civiscope-citizen-api"
VM_ADDRESS = "10.82.13.2"
ROUTER = "citizen-egress-router"
NAT = "citizen-egress-nat"
RULE = "citizen-worker-cdn-https"
DENY_ALL = "citizen-vm-egress-deny"
GOOGLE_RULE = "citizen-google-https"
GOOGLE_VIP = "199.36.153.8/30"
STATES = ("baseline", "applied", "closed")


def tail(url: str | None) -> str:
    return (url or "").rstrip("/").rsplit("/", 1)[-1]


# Every read cloud-egress.sh makes, in order, and the JSON type gcloud prints for it.
READS = {"instances": list, "subnet": dict, "firewalls": list, "routers": list, "effective": dict}


class InventoryError(Exception):
    """A read that failed, printed nothing usable, or can't be the whole listing."""


def load(directory: Path, name: str):
    wanted = READS[name]
    try:
        text = (directory / f"{name}.json").read_text()
    except OSError as error:
        raise InventoryError(f"{name}: not read ({error.strerror})") from None
    if not text.strip():
        raise InventoryError(f"{name}: gcloud printed nothing")
    try:
        value = json.loads(text)
    except ValueError as error:
        raise InventoryError(f"{name}: not JSON ({error})") from None
    if not isinstance(value, wanted):
        raise InventoryError(
            f"{name}: expected a JSON {wanted.__name__}, got {type(value).__name__}"
        )
    if isinstance(value, list) and not all(isinstance(item, dict) for item in value):
        raise InventoryError(f"{name}: a listed item isn't an object")
    return value


def load_inventory(directory: Path) -> dict:
    marker = directory / "complete"
    if not marker.is_file() or marker.read_text().split() != list(READS):
        raise InventoryError("the reads didn't all finish (no complete marker)")
    data = {name: load(directory, name) for name in READS}
    if data["subnet"].get("name") != SUBNET:
        raise InventoryError(f"subnet: described {data['subnet'].get('name')!r}, not {SUBNET}")
    listed = data["effective"].get("firewalls")
    if not isinstance(listed, list) or not any(
        isinstance(rule, dict) and rule.get("name") == DENY_ALL for rule in listed
    ):
        # The deny-all applies to the VM, so a listing without it isn't the whole listing.
        raise InventoryError(f"effective: {DENY_ALL} isn't listed for {VM}, listing incomplete")
    return data


def load_ranges(path: Path) -> list[str]:
    ranges = []
    for line in path.read_text().splitlines():
        value = line.split("#", 1)[0].strip()
        if value:
            ranges.append(str(ipaddress.ip_network(value)))
    if not ranges:
        raise SystemExit(f"no ranges in {path}")
    return ranges


def protocols(rule: dict, key: str) -> list[tuple[str, tuple[str, ...]]]:
    return sorted(
        (item.get("IPProtocol", ""), tuple(item.get("ports", ()))) for item in rule.get(key, ())
    )


def rule_shape(rule: dict) -> dict:
    """The fields that decide what a VPC firewall rule does."""
    log = rule.get("logConfig") or {}
    return {
        "network": tail(rule.get("network")),
        "direction": rule.get("direction"),
        "priority": rule.get("priority"),
        "allowed": protocols(rule, "allowed"),
        "denied": protocols(rule, "denied"),
        "destinationRanges": sorted(rule.get("destinationRanges", ())),
        "sourceRanges": sorted(rule.get("sourceRanges", ())),
        "sourceTags": sorted(rule.get("sourceTags", ())),
        "sourceServiceAccounts": sorted(rule.get("sourceServiceAccounts", ())),
        "targetTags": sorted(rule.get("targetTags", ())),
        "targetServiceAccounts": sorted(rule.get("targetServiceAccounts", ())),
        "disabled": bool(rule.get("disabled", False)),
        "log": (bool(log.get("enable", False)), log.get("metadata") if log.get("enable") else None),
    }


def expected_rule(direction, priority, allowed=(), denied=(), destinations=(), log=(False, None)):
    return {
        "network": VPC,
        "direction": direction,
        "priority": priority,
        "allowed": sorted(allowed),
        "denied": sorted(denied),
        "destinationRanges": sorted(destinations),
        "sourceRanges": [],
        "sourceTags": [],
        "sourceServiceAccounts": [],
        "targetTags": [TAG],
        "targetServiceAccounts": [],
        "disabled": False,
        "log": log,
    }


def expected_rules(ranges: list[str]) -> dict[str, dict]:
    return {
        DENY_ALL: expected_rule("EGRESS", 1000, denied=[("all", ())], destinations=["0.0.0.0/0"]),
        GOOGLE_RULE: expected_rule(
            "EGRESS", 900, allowed=[("tcp", ("443",))], destinations=[GOOGLE_VIP]
        ),
        RULE: expected_rule(
            "EGRESS",
            900,
            allowed=[("tcp", ("443",))],
            destinations=ranges,
            log=(True, "EXCLUDE_ALL_METADATA"),
        ),
    }


def expected_nat() -> dict:
    return {
        "sourceSubnetworkIpRangesToNat": "LIST_OF_SUBNETWORKS",
        "subnetworks": [(SUBNET, ("ALL_IP_RANGES",))],
        "natIpAllocateOption": "AUTO_ONLY",
        "natIps": [],
        "minPortsPerVm": 64,
        "enableDynamicPortAllocation": False,
        "log": (True, "ERRORS_ONLY"),
        "endpointTypes": ["ENDPOINT_TYPE_VM"],
        "rules": 0,
    }


def nat_shape(nat: dict) -> dict:
    log = nat.get("logConfig") or {}
    return {
        "sourceSubnetworkIpRangesToNat": nat.get("sourceSubnetworkIpRangesToNat"),
        "subnetworks": sorted(
            (tail(item.get("name")), tuple(sorted(item.get("sourceIpRangesToNat", ()))))
            for item in nat.get("subnetworks", ())
        ),
        "natIpAllocateOption": nat.get("natIpAllocateOption"),
        "natIps": sorted(nat.get("natIps", ())),
        "minPortsPerVm": nat.get("minPortsPerVm"),
        "enableDynamicPortAllocation": bool(nat.get("enableDynamicPortAllocation", False)),
        "log": (bool(log.get("enable", False)), log.get("filter")),
        "endpointTypes": sorted(nat.get("endpointTypes") or ["ENDPOINT_TYPE_VM"]),
        "rules": len(nat.get("rules", ())),
    }


def differences(name: str, seen: dict, wanted: dict) -> list[str]:
    return [
        f"{name}: {key} is {seen.get(key)!r}, expected {wanted[key]!r}"
        for key in wanted
        if seen.get(key) != wanted[key]
    ]


def check_instances(instances: list[dict]) -> tuple[list[str], dict | None]:
    problems = []
    vm = None
    for instance in instances:
        tags = (instance.get("tags") or {}).get("items", ())
        in_subnet = any(
            tail(nic.get("subnetwork")) == SUBNET and tail(nic.get("network")) == VPC
            for nic in instance.get("networkInterfaces", ())
        )
        if instance.get("name") == VM:
            vm = instance
        elif TAG in tags or in_subnet:
            problems.append(
                f"instance {instance.get('name')} also has the {TAG} tag or sits in {SUBNET}: "
                "the allow rule or the NAT would cover it too"
            )
    if vm is None:
        return [*problems, f"instance {VM} not found"], None
    nics = vm.get("networkInterfaces", ())
    if TAG not in (vm.get("tags") or {}).get("items", ()):
        problems.append(f"{VM} doesn't have the {TAG} tag")
    if len(nics) != 1:
        problems.append(f"{VM} has {len(nics)} network interfaces, expected 1")
    for nic in nics:
        where = (tail(nic.get("network")), tail(nic.get("subnetwork")), nic.get("networkIP"))
        if where != (VPC, SUBNET, VM_ADDRESS):
            problems.append(f"{VM} interface is {where}, expected {(VPC, SUBNET, VM_ADDRESS)}")
        if nic.get("accessConfigs") or nic.get("ipv6AccessConfigs"):
            problems.append(f"{VM} has an external or IPv6 address")
        if nic.get("stackType", "IPV4_ONLY") != "IPV4_ONLY":
            problems.append(f"{VM} interface stack is {nic.get('stackType')}, expected IPV4_ONLY")
    if vm.get("canIpForward"):
        problems.append(f"{VM} can forward IP packets")
    return problems, vm


def check_subnet(subnet: dict | None) -> list[str]:
    if not subnet:
        return [f"subnet {SUBNET} not found"]
    seen = (
        tail(subnet.get("network")),
        tail(subnet.get("region")),
        subnet.get("ipCidrRange"),
        subnet.get("stackType", "IPV4_ONLY"),
        bool(subnet.get("secondaryIpRanges")),
    )
    wanted = (VPC, REGION, SUBNET_RANGE, "IPV4_ONLY", False)
    return [] if seen == wanted else [f"subnet {SUBNET} is {seen}, expected {wanted}"]


def applies_to(rule: dict, vm: dict) -> bool:
    tags = set((vm.get("tags") or {}).get("items", ()))
    accounts = {item.get("email") for item in vm.get("serviceAccounts", ())}
    target_tags = set(rule.get("targetTags", ()))
    target_accounts = set(rule.get("targetServiceAccounts", ()))
    if not target_tags and not target_accounts:
        return True
    return bool(target_tags & tags) or bool(target_accounts & accounts)


def check_firewalls(rules: list[dict], effective: dict | None, vm: dict | None, ranges):
    """Problems that hold in every state, and whether our allow rule exists and is exact."""
    problems = []
    wanted = expected_rules(ranges)
    on_vpc = {rule.get("name"): rule for rule in rules if tail(rule.get("network")) == VPC}
    for name in (DENY_ALL, GOOGLE_RULE):
        if name not in on_vpc:
            problems.append(f"firewall rule {name} is missing")
        else:
            problems += differences(name, rule_shape(on_vpc[name]), wanted[name])
    ours = on_vpc.get(RULE)
    if ours is not None:
        problems += differences(RULE, rule_shape(ours), wanted[RULE])
    known = {DENY_ALL, GOOGLE_RULE, RULE}
    candidates = list(on_vpc.values())
    if effective is not None:
        candidates += list(effective.get("firewalls") or ())
    for rule in candidates:
        if (
            rule.get("name") not in known
            and rule.get("direction") == "EGRESS"
            and rule.get("allowed")
            and not rule.get("disabled", False)
            and (vm is None or applies_to(rule, vm))
        ):
            problems.append(f"firewall rule {rule.get('name')} also allows egress from {VM}")
    if effective is None:
        problems.append(f"no effective firewall listing for {VM}")
    else:
        for policy in effective.get("firewallPolicys") or ():
            for rule in policy.get("rules") or ():
                action = rule.get("action")
                if rule.get("disabled") or action in ("goto_next", "deny"):
                    continue
                if rule.get("direction") == "EGRESS" or action != "allow":
                    problems.append(
                        f"firewall policy {policy.get('name')} ({policy.get('type')}) rule "
                        f"{rule.get('priority')} is {action} {rule.get('direction')}: "
                        "it can decide egress before or after the VPC rules"
                    )
    return problems, ours is not None


def check_routers(routers: list[dict]) -> tuple[list[str], bool, bool]:
    problems = []
    router_present = nat_present = False
    for router in routers:
        if tail(router.get("network")) != VPC:
            continue
        name = router.get("name")
        if name != ROUTER:
            problems.append(f"router {name} is on {VPC} too: its NAT or routes are not ours")
            continue
        router_present = True
        if tail(router.get("region")) != REGION:
            problems.append(f"{ROUTER} is in {tail(router.get('region'))}, expected {REGION}")
        if router.get("bgpPeers") or router.get("interfaces"):
            problems.append(f"{ROUTER} has BGP peers or interfaces, expected none")
        for nat in router.get("nats") or ():
            if nat.get("name") != NAT:
                problems.append(f"{ROUTER} carries another NAT, {nat.get('name')}")
                continue
            nat_present = True
            problems += differences(NAT, nat_shape(nat), expected_nat())
    return problems, router_present, nat_present


def evaluate(directory: Path, ranges: list[str]) -> tuple[list[str], dict[str, bool]]:
    data = load_inventory(directory)
    problems, vm = check_instances(data["instances"])
    problems += check_subnet(data["subnet"])
    firewall_problems, rule_present = check_firewalls(
        data["firewalls"], data["effective"], vm, ranges
    )
    problems += firewall_problems
    router_problems, router_present, nat_present = check_routers(data["routers"])
    problems += router_problems
    presence = {"router": router_present, "nat": nat_present, "rule": rule_present}
    return problems, presence


def matches(state: str, presence: dict[str, bool]) -> bool:
    wanted = {
        "baseline": {"router": False, "nat": False, "rule": False},
        "applied": {"router": True, "nat": True, "rule": True},
        "closed": {"router": True, "nat": True, "rule": False},
    }[state]
    return presence == wanted


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3) or (len(argv) == 3 and argv[2] not in STATES):
        print(f"usage: python3 cloud_state.py <dir> <ranges> [{'|'.join(STATES)}]", file=sys.stderr)
        return 64
    directory, ranges = Path(argv[0]), load_ranges(Path(argv[1]))
    try:
        problems, presence = evaluate(directory, ranges)
    except InventoryError as error:
        print(f"inventory incomplete: {error}")
        print("state: unknown")
        return 2
    found = [state for state in STATES if matches(state, presence)]
    for problem in problems:
        print(f"problem: {problem}")
    present = ", ".join(
        f"{name} {'present' if here else 'absent'}" for name, here in presence.items()
    )
    print(f"ours: {present}")
    # partial: some of ours exist, each exactly as expected (an apply that stopped half way).
    state = found[0] if found else "partial"
    print(f"state: {state}{' (with problems)' if problems else ''}")
    if len(argv) == 3:
        return 0 if not problems and state == argv[2] else 1
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
