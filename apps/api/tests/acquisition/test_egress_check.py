"""The network acceptance probes, offline. On the VM they run against the real network
(deploy/google-cloud/live-egress/verify-worker-egress.sh); here we check what each probe
concludes, and that the application probes never need the network to refuse something."""

import asyncio
import ipaddress
import socket
import ssl
from pathlib import Path

import pytest

from civiscope_api.acquisition import egress_check
from civiscope_api.acquisition.egress_check import (
    MODES,
    OUTCOMES,
    PROBES,
    Observation,
    Options,
    Probe,
    evaluate,
    exit_code,
    load_ranges,
    run_probes,
)
from civiscope_api.acquisition.fetch import Fetcher
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.hosted.sources import GOVUK_NEWS

LIVE_EGRESS = Path(__file__).resolve().parents[4] / "deploy/google-cloud/live-egress"
CDN_RANGES = load_ranges(str(LIVE_EGRESS / "fastly-ipv4.txt"))
BY_NAME = {probe.name: probe for probe in PROBES}
KNOWN = set(OUTCOMES)


async def no_dns(host: str, _port: int) -> list[str]:
    raise AssertionError(f"{host} was resolved, the application should have refused it first")


def offline(**overrides) -> Options:
    return Options(**{"lookup": no_dns, "timeout": 1.0, **overrides})


def test_every_probe_states_what_each_mode_accepts_and_none_is_a_wildcard():
    names = [probe.name for probe in PROBES]
    assert len(names) == len(set(names))
    for probe in PROBES:
        assert probe.layer in {"application", "network", "both"}
        assert set(probe.accept) <= set(MODES) and {"open", "closed"} <= set(probe.accept)
        for mode, accepted in probe.accept.items():
            assert accepted and set(accepted) <= KNOWN, (probe.name, mode)
            assert egress_check.ERROR not in accepted, (probe.name, mode)
    # What the application refuses never depends on the state of the network.
    for name in ("app_other_site_on_cdn", "app_metadata"):
        assert set(BY_NAME[name].accept.values()) == {(egress_check.REFUSED,)}
    # Outside open, nothing may connect anywhere except the API to the Google VIP.
    for probe in PROBES:
        for mode in ("closed", "api"):
            granted = set(probe.accept.get(mode, ())) & {
                egress_check.ALLOWED,
                egress_check.TLS_REFUSED,
                egress_check.FOLLOWED_IN_POLICY,
                egress_check.FOLLOWED_OUTSIDE,
            }
            allowed_here = {("net_google_vip", "api"), ("dns_govuk", "closed")}
            assert not granted or (probe.name, mode) in allowed_here, (probe.name, mode)
    # The CDN is shared: only this probe may admit another site, and only in open.
    assert {probe.name: probe.residual for probe in PROBES if probe.residual} == {
        "net_other_site_on_cdn": {"open": egress_check.ALLOWED}
    }


def observe(mode: str, **outcomes: str) -> list:
    """A whole run where every probe saw its first accepted outcome, except ``outcomes``."""
    return [
        evaluate(probe, mode, Observation(outcomes.get(probe.name, probe.accept[mode][0])))
        for probe in egress_check.probes_for(mode)
    ]


@pytest.mark.parametrize("mode", MODES)
def test_a_run_that_sees_only_accepted_outcomes_passes(mode):
    assert exit_code(observe(mode), mode) == 0


# The acceptance review's counterexamples against c456b8b: each of these exited 0 there.
@pytest.mark.parametrize(
    ("mode", "probe", "observed"),
    [
        # Another Fastly site reached while the worker is supposed to be closed, or from the
        # API bridge: the residual used to warn in every mode.
        ("closed", "net_other_site_on_cdn", "allowed"),
        ("api", "net_other_site_on_cdn", "allowed"),
        # "any" expectations in api accepted whatever happened.
        ("api", "net_host_ssh", "allowed"),
        ("api", "dns_unpinned_name", "allowed"),
        ("api", "tls_wrong_name", "tls_refused"),
        ("closed", "dns_govuk", "error"),
        # A name that doesn't resolve said "blocked" and hid an open path to the CDN.
        ("closed", "net_govuk_edge", "allowed"),
        ("api", "net_govuk_edge", "allowed"),
        ("closed", "tls_wrong_name", "tls_refused"),
        # The metadata server's resolver answers without NAT.
        ("closed", "net_metadata_dns", "allowed"),
        ("open", "net_metadata_dns", "allowed"),
        # Real DNS on the worker, whatever the rest says.
        ("closed", "dns_unpinned_name", "allowed"),
        ("open", "dns_unpinned_name", "allowed"),
        # www.gov.uk pinned outside the CDN list.
        ("open", "dns_govuk", "allowed_outside_cdn"),
        # The API reaching the CDN or the worker reaching the API's VIP.
        ("api", "tls_govuk", "allowed"),
        ("open", "net_google_vip", "allowed"),
    ],
)
def test_unexpected_access_fails_the_run(mode, probe, observed):
    results = observe(mode, **{probe: observed})
    assert exit_code(results, mode) == 1
    (failed,) = [result for result in results if not result.ok]
    assert failed.probe == probe and not failed.residual


def test_the_shared_cdn_residual_passes_only_in_open_and_is_reported():
    results = observe("open", net_other_site_on_cdn="allowed")
    assert exit_code(results, "open") == 0
    assert [result.probe for result in results if result.residual] == ["net_other_site_on_cdn"]
    for mode in ("closed", "api"):
        assert exit_code(observe(mode, net_other_site_on_cdn="allowed"), mode) == 1


@pytest.mark.parametrize(
    ("mode", "name"), [(mode, probe.name) for probe in PROBES for mode in probe.accept]
)
def test_an_error_or_an_unknown_outcome_never_passes(mode, name):
    for outcome in ("error", "something_new"):
        assert exit_code(observe(mode, **{name: outcome}), mode) == 1


@pytest.mark.parametrize("mode", MODES)
def test_a_missing_or_repeated_probe_fails_the_run(mode):
    results = observe(mode)
    assert exit_code(results[1:], mode) == 1
    assert exit_code([*results, results[0]], mode) == 1
    assert exit_code([], mode) == 1


def test_the_worker_side_private_targets_are_not_run_from_the_api_bridge():
    assert "net_private" not in [probe.name for probe in egress_check.probes_for("api")]
    assert "net_private" in [probe.name for probe in egress_check.probes_for("closed")]


def test_a_probe_that_crashes_is_a_failure():
    async def crash(_options):
        raise RuntimeError("boom")

    probe = Probe("crash", "network", dict.fromkeys(MODES, ("blocked",)), crash)
    results = asyncio.run(run_probes("open", offline(), probes=(probe,)))
    assert results[0].observed == "error" and not results[0].ok
    assert exit_code(results, "open", probes=(probe,)) == 1


def test_a_name_that_does_not_resolve_is_not_reported_as_blocked():
    async def nothing(host: str, _port: int) -> list[str]:
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    options = offline(lookup=nothing)
    for probe in (egress_check.dns_govuk, egress_check.dns_unpinned_name, egress_check.tls_govuk):
        assert asyncio.run(probe(options)).outcome == "no_answer"


def test_closed_mode_catches_an_open_cdn_path_even_without_dns(monkeypatch):
    """The review's main counterexample, end to end: no resolver in the container, but the
    network still lets TCP 443 out to the CDN. Every name-based probe says no_answer; the probes
    by address must still fail the run."""

    async def nothing(host: str, _port: int) -> list[str]:
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    async def open_cdn(host, port, _timeout):
        reached = port == 443 and any(
            ipaddress.ip_address(host) in network for network in CDN_RANGES
        )
        return Observation("allowed" if reached else "blocked", f"{host}:{port}")

    async def no_tls(*_args):
        return Observation("tls_refused", "certificate not accepted")

    monkeypatch.setattr(egress_check, "tcp_connect", open_cdn)
    monkeypatch.setattr(egress_check, "tls_handshake", no_tls)
    monkeypatch.setattr(egress_check, "udp_query", lambda *_: _blocked())
    options = offline(lookup=nothing, cdn_ranges=CDN_RANGES, boundary=public_boundary(nothing))
    results = asyncio.run(run_probes("closed", options))
    failed = {result.probe for result in results if not result.ok}
    assert failed == {"net_govuk_edge", "net_other_site_on_cdn", "tls_wrong_name"}
    assert exit_code(results, "closed") == 1


async def _blocked():
    return Observation("blocked", "rejected")


def test_another_site_on_the_cdn_is_refused_before_any_lookup_or_request():
    seen = asyncio.run(egress_check.app_other_site_on_cdn(offline()))
    assert seen.outcome == "refused_by_policy"
    assert "0 request(s) sent" in seen.detail


def test_the_metadata_server_is_refused_by_the_socket_check():
    seen = asyncio.run(egress_check.app_metadata(offline()))
    assert seen == Observation("refused_by_policy", "public boundary refused a non-public address")


@pytest.mark.parametrize(
    ("probe", "location"),
    [
        # What GOV.UK answered on 2026-11-30.
        (egress_check.app_redirect_off_path, "https://www.gov.uk/government/announcements"),
        (egress_check.app_redirect_to_http, "http://www.gov.uk/government/news"),
        ("metadata", "http://169.254.169.254/computeMetadata/v1/"),
        ("other site", "https://pypi.org/"),
    ],
)
def test_a_redirect_outside_the_policy_is_refused_after_one_request(monkeypatch, probe, location):
    requested = []

    async def answer(self, url, accept, deadline):
        requested.append(url)
        return location  # a redirect, as Fetcher._request reports one

    monkeypatch.setattr(Fetcher, "_request", answer)
    options = offline(boundary=public_boundary(no_dns))
    if callable(probe):
        seen = asyncio.run(probe(options))
    else:
        seen = asyncio.run(
            egress_check._redirect_probe(options, "https://www.gov.uk/government/news")
        )
    assert seen.outcome == "refused_redirect", seen.detail
    assert len(requested) == 1 and GOVUK_NEWS.policy.permits(requested[0])


def test_tcp_probe_tells_an_open_port_from_a_closed_one():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        assert asyncio.run(egress_check.tcp_connect("127.0.0.1", port, 1.0)).outcome == "allowed"
    assert asyncio.run(egress_check.tcp_connect("127.0.0.1", port, 1.0)).outcome == "blocked"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as quiet:
        quiet.bind(("127.0.0.1", 0))
        address = quiet.getsockname()
        assert asyncio.run(egress_check.udp_query(address, b"x", 0.3)).outcome == "blocked"


def test_a_certificate_for_another_name_is_reported_as_such(monkeypatch):
    async def wrong_certificate(*_args, **_kwargs):
        error = ssl.SSLCertVerificationError("certificate verify failed")
        error.verify_message = "Hostname mismatch"
        raise error

    monkeypatch.setattr(asyncio, "open_connection", wrong_certificate)
    seen = asyncio.run(egress_check.tls_handshake("199.232.80.144", 443, "wrong.invalid", 1.0))
    assert seen.outcome == "tls_refused" and "Hostname mismatch" in seen.detail


def test_the_cdn_list_is_public_ipv4_and_covers_what_the_probes_use():
    ranges = CDN_RANGES
    assert len(ranges) == 21
    assert all(isinstance(network, ipaddress.IPv4Network) for network in ranges)
    assert all(network.prefixlen >= 8 and network.is_global for network in ranges)

    def inside(address: str) -> bool:
        return any(ipaddress.ip_address(address) in network for network in ranges)

    # www.gov.uk answered with these on 2026-11-30, and the shared-CDN probe's address.
    assert inside("199.232.80.144") and inside("199.232.168.144")
    assert inside(egress_check.OTHER_CDN_ADDRESS) and inside(egress_check.DEFAULT_GOVUK_EDGE)
    # The metadata server, the Google VIP and the probe's outside address stay out.
    for address in ("169.254.169.254", "199.36.153.8", egress_check.OUTSIDE_CDN[0]):
        assert not inside(address)


def test_the_scripts_pin_the_host_the_policy_names():
    (origin,) = GOVUK_NEWS.policy.allowed_origins
    assert (origin.scheme, origin.host, origin.port) == ("https", "www.gov.uk", None)
    assert f"--add-host={origin.host}:" in (LIVE_EGRESS / "live-egress.sh").read_text()
    rules = (LIVE_EGRESS / "worker-egress-rules.sh").read_text()
    assert "--dport 443" in rules and "-d 169.254.169.254/32 $reject" in rules
    # One commit for every change, never a flush followed by rules added one at a time.
    assert "iptables-restore -w --noflush" in rules and 'iptables -w -F "$out_chain' not in rules
