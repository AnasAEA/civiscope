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


async def no_dns(host: str, _port: int) -> list[str]:
    raise AssertionError(f"{host} was resolved, the application should have refused it first")


def offline(**overrides) -> Options:
    return Options(lookup=no_dns, timeout=1.0, **overrides)


def test_every_probe_states_what_each_mode_expects():
    for probe in PROBES:
        assert set(probe.expect) == set(MODES), probe.name
        assert probe.layer in {"application", "network", "both"}
    # What the application refuses never depends on the state of the network.
    for probe in PROBES:
        if probe.name in {"app_other_site_on_cdn", "app_metadata"}:
            assert set(probe.expect.values()) == {"blocked"}, probe.name
    names = [probe.name for probe in PROBES]
    assert len(names) == len(set(names))
    # The CDN is shared: only this probe may admit another site, and only as a warning.
    assert [probe.name for probe in PROBES if probe.residual] == ["net_other_site_on_cdn"]


def test_a_failed_probe_fails_the_run_and_a_residual_only_warns():
    blocked = Probe("strict", "network", dict.fromkeys(MODES, "blocked"), None)
    residual = Probe("shared", "network", dict.fromkeys(MODES, "blocked"), None, residual=True)
    anything = Probe("any", "network", dict.fromkeys(MODES, "any"), None)
    assert exit_code([evaluate(blocked, "open", Observation("blocked"))]) == 0
    assert exit_code([evaluate(blocked, "open", Observation("allowed"))]) == 1
    assert exit_code([evaluate(residual, "open", Observation("allowed"))]) == 0
    assert exit_code([evaluate(anything, "open", Observation("error"))]) == 0


def test_a_probe_that_crashes_is_a_failure():
    async def crash(_options):
        raise RuntimeError("boom")

    probe = Probe("crash", "network", dict.fromkeys(MODES, "blocked"), crash)
    results = asyncio.run(run_probes("open", offline(), probes=(probe,)))
    assert results[0].observed == "error" and not results[0].ok
    assert exit_code(results) == 1


def test_another_site_on_the_cdn_is_refused_before_any_lookup_or_request():
    seen = asyncio.run(egress_check.app_other_site_on_cdn(offline()))
    assert seen.outcome == "blocked"
    assert "0 request(s) sent" in seen.detail


def test_the_metadata_server_is_refused_by_the_socket_check():
    seen = asyncio.run(egress_check.app_metadata(offline()))
    assert seen == Observation("blocked", "public boundary refused a non-public address")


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


def test_a_certificate_for_another_name_is_reported_as_such(monkeypatch):
    async def wrong_certificate(*_args, **_kwargs):
        error = ssl.SSLCertVerificationError("certificate verify failed")
        error.verify_message = "Hostname mismatch"
        raise error

    monkeypatch.setattr(asyncio, "open_connection", wrong_certificate)
    seen = asyncio.run(egress_check.tls_handshake("www.gov.uk", 443, "wrong.invalid", 1.0))
    assert seen.outcome == "tls_refused" and "Hostname mismatch" in seen.detail


def test_the_cdn_list_is_public_ipv4_and_covers_what_the_probes_use():
    ranges = load_ranges(str(LIVE_EGRESS / "fastly-ipv4.txt"))
    assert len(ranges) == 21
    assert all(isinstance(network, ipaddress.IPv4Network) for network in ranges)
    assert all(network.prefixlen >= 8 and network.is_global for network in ranges)

    def inside(address: str) -> bool:
        return any(ipaddress.ip_address(address) in network for network in ranges)

    # www.gov.uk answered with these on 2026-11-30, and the shared-CDN probe's address.
    assert inside("199.232.80.144") and inside("199.232.168.144")
    assert inside(egress_check.OTHER_CDN_ADDRESS)
    # The metadata server, the Google VIP and the probe's outside address stay out.
    for address in ("169.254.169.254", "199.36.153.8", egress_check.OUTSIDE_CDN[0]):
        assert not inside(address)


def test_the_scripts_pin_the_host_the_policy_names():
    (origin,) = GOVUK_NEWS.policy.allowed_origins
    assert (origin.scheme, origin.host, origin.port) == ("https", "www.gov.uk", None)
    assert f"--add-host={origin.host}:" in (LIVE_EGRESS / "live-egress.sh").read_text()
    rules = (LIVE_EGRESS / "worker-egress-rules.sh").read_text()
    assert "--dport 443" in rules and "-d 169.254.169.254/32 -j REJECT" in rules
