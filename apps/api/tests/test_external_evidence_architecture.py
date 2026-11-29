"""Acceptance and adversarial regression tests for the external evidence architecture.

Test tiers are explicitly distinguished:
1. Unit / policy tests: URL hygiene, reserved-domain suffix validation, and overlap guardrails.
2. Controlled local HTTPS fixture test: runs the real ``collect()`` HTTP/TLS/robots.txt/extraction
   pipeline against a local ``ThreadingHTTPServer`` on ``127.0.0.1`` with two distinct contributors
   (``intake`` + ``contribute`` -> ``claim``/``finish`` -> ``union_for``/``finish``), verifying
   supplier attribution, self-review refusal (``review.store._check_input_authority``), and
   ``export_catalog()``. This is a controlled local HTTP fixture, NOT a live internet fetch.
3. Constructed-artifact PostgreSQL integration tests: persist constructed ``ArtifactVersion``
   fixtures through the normal ``checkpoint_store`` lifecycle for backward-compatible GOV.UK and
   two external EU DSA cases, plus adversarial negative publication and redistribution gates.
   Actual live-source internet fetches are excluded from automated tests and run only in isolated
   operator pilot runs.
"""

import asyncio
import ipaddress
import ssl
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from uuid import uuid4

import aiohttp
import psycopg
import pytest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from civiscope_api import checkpoint_store
from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.external import (
    external_url_policy,
    is_public_external_url,
)
from civiscope_api.acquisition.extract import EXTRACTION_METHOD, extract_html
from civiscope_api.acquisition.network import NetworkBoundary, _StaticResolver
from civiscope_api.acquisition.sources import FeedSource
from civiscope_api.checkpoint_store import BootstrapAttribution
from civiscope_api.contracts import (
    AcquisitionRequest,
    AcquisitionResult,
    ArtifactVersion,
    BudgetConsumption,
    ConnectorKind,
    CoverageLimitation,
    CoverageLimitationCode,
    DiscoveryMethod,
    ExtractionStatus,
    FetchStatus,
    InvestigationRunResult,
    Passage,
    ProvenanceRef,
    ResponseMetadata,
    RunStatus,
    SourcePolicy,
    StopReason,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)
from civiscope_api.contracts.common import content_fingerprint
from civiscope_api.contracts.reports import ContributorContext, ReportSubmission
from civiscope_api.hosted import operator
from civiscope_api.hosted.sources import EXTERNAL_PUBLIC_WEB, GOVUK_NEWS
from civiscope_api.investigation.orchestration import assemble_investigation
from civiscope_api.investigation.pipeline import analyze
from civiscope_api.publication_export import (
    CatalogApproval,
    CorrectionApproval,
    InvestigationApproval,
    PublicationRefusal,
    SourceApproval,
    VersionApproval,
    export_catalog,
    project_version,
)
from civiscope_api.retrieval.bm25 import BM25Baseline
from civiscope_api.review.store import ReviewError, _check_input_authority

NOW = datetime(2026, 11, 29, 10, 30, tzinfo=UTC)
CC_BY_4 = "Creative Commons Attribution 4.0 International (CC BY 4.0)"
EC_LEGAL = "https://commission.europa.eu/legal-notice_en"
X_FINE_URL = (
    "https://digital-strategy.ec.europa.eu/en/news/"
    "commission-fines-x-eu120-million-under-digital-services-act"
)
X_PLAN_URL = (
    "https://digital-strategy.ec.europa.eu/en/news/"
    "commission-accepts-xs-action-plan-comply-digital-services-act"
)
X_APPEAL_URL = "https://euperspectives.eu/2026/02/social-platform-x-challenges-e120m-eu-fine/"
TT_DESIGN_URL = (
    "https://digital-strategy.ec.europa.eu/en/news/"
    "commission-preliminarily-finds-tiktoks-addictive-design-breach-digital-services-act"
)
TT_DPA_URL = (
    "https://digitalpolicyalert.org/event/"
    "45494-european-commission-issued-preliminary-findings-against-tiktok"
)


def _artifact(
    url: str,
    title: str,
    body_text: str,
    policy: SourcePolicy,
    *,
    connector: ConnectorKind = ConnectorKind.PUBLIC,
    discovery: DiscoveryMethod = DiscoveryMethod.SEED,
) -> ArtifactVersion:
    html_str = (
        f"<html><head><title>{title}</title></head>"
        f"<body><main><h1>{title}</h1><p>{body_text}</p></main></body></html>"
    )
    raw = html_str.encode()
    doc = extract_html(raw, base_url=url, content_type="text/html")
    aid = artifact_id_for(url)
    td = text_digest(doc.text)
    vid = artifact_version_id_for(aid, td, EXTRACTION_METHOD)
    return ArtifactVersion(
        version_id=vid,
        artifact_id=aid,
        source_url=url,
        title=doc.title,
        text=doc.text,
        text_digest=td,
        content_digest=sha256_digest(raw),
        passages=tuple(
            Passage(passage_id=f"p{i}", start=start, end=end)
            for i, (start, end) in enumerate(doc.passages, 1)
        ),
        extraction=EXTRACTION_METHOD,
        declared_published_at=doc.declared_published_at,
        provenance=ProvenanceRef(
            run_id="run_placeholder",
            requested_url=url,
            connector=connector,
            source_policy=policy.ref,
            discovery_method=discovery,
            collected_at=NOW,
        ),
    )


def _mark_hosted(database):
    with psycopg.connect(str(database.database_url), row_factory=dict_row) as conn:
        operator.mark_hosted(conn)
        conn.commit()
    return database.model_copy(
        update={
            "hosted_api_enabled": True,
            "checkpoint_enabled": False,
            "checkpoint_environment": "hosted",
            "hosted_access_mode": "read_write",
        }
    )


def _persist_via_application_path(
    database,
    *,
    profile,
    artifacts: list[ArtifactVersion],
    connector: ConnectorKind = ConnectorKind.PUBLIC,
    private_note: str = "private citizen note that must never leak",
):
    """Persist an investigation through the normal ``checkpoint_store`` lifecycle:
    ``intake`` -> contribution ``claim``/``finish`` -> reassemble ``claim``/``finish``.
    Verifies real ``reports``, ``receipts``, ``contributions``, ``artifact_versions``,
    ``run_artifacts``, and ``assembly_manifest`` supplier attribution are populated.
    """
    principal_id = uuid4()
    with checkpoint_store.connection(database) as conn:
        conn.execute(
            "INSERT INTO principals (id, kind, enabled, identity_verified) "
            "VALUES (%s, 'human', true, true)",
            (principal_id,),
        )
        attribution = BootstrapAttribution(
            kind="hosted_identity",
            contributor_principal_id=principal_id,
            attributed_by_principal_id=principal_id,
        )
        report = ReportSubmission(
            collection_id=profile.name,
            submitted_url=artifacts[0].source_url,
            excerpt=private_note,
            contributor=ContributorContext(session_ref=f"sess_{uuid4().hex[:12]}", language="en"),
            idempotency_key=f"idem-{uuid4().hex[:16]}",
        )
        accepted = checkpoint_store.intake(
            conn,
            report,
            database.receipt_signing_key.get_secret_value(),
            attribution=attribution,
            hosted_profile=profile,
        )
        inv_row = conn.execute(
            "SELECT report_id FROM receipts WHERE id = %s",
            (accepted.receipt_id,),
        ).fetchone()
        inv_id = inv_row["report_id"]
        conn.commit()

    # 1. Claim and finish the contribution job (stores artifacts + wakes reassembly).
    contrib_job = checkpoint_store.claim(database)
    assert contrib_job is not None and contrib_job["kind"] == "contribution"
    req = AcquisitionRequest.model_validate(contrib_job["request"])
    bound_artifacts = tuple(
        a.model_copy(update={"provenance": a.provenance.model_copy(update={"run_id": req.run_id})})
        for a in artifacts
    )
    acquisitions = tuple(
        AcquisitionResult(
            requested_url=a.provenance.requested_url,
            final_url=a.source_url,
            fetch_status=FetchStatus.FETCHED,
            discovery_method=a.provenance.discovery_method,
            discovery_parent_url=None if idx == 0 else bound_artifacts[0].source_url,
            depth=0 if idx == 0 else 1,
            connector=connector,
            source_policy=req.source_policy,
            response=ResponseMetadata(
                http_status=200,
                content_type="text/html; charset=utf-8",
                body_bytes=len(a.text.encode("utf-8")),
            ),
            extraction_status=ExtractionStatus.EXTRACTED,
            artifact_version_id=a.version_id,
            title=a.title,
            content_digest=a.content_digest,
            collected_at=NOW,
        )
        for idx, a in enumerate(bound_artifacts)
    )
    run = InvestigationRunResult(
        request=req,
        connector=connector,
        status=RunStatus.COMPLETE,
        stop_reason=StopReason.FRONTIER_EXHAUSTED,
        started_at=NOW,
        finished_at=NOW,
        acquisitions=acquisitions,
        artifacts=bound_artifacts,
        budget=BudgetConsumption(
            page_fetch_attempts=len(bound_artifacts),
            discovery_requests=0,
            retries=0,
            bytes_received=sum(len(a.text.encode("utf-8")) for a in bound_artifacts),
            elapsed_seconds=0.1,
        ),
        coverage_limitations=(
            CoverageLimitation(
                code=CoverageLimitationCode.BOUNDED_SCOPE,
                detail="Bounded by source policy.",
            ),
        ),
    )
    contrib_version = assemble_investigation(run, analyze(run, BM25Baseline()))
    assert checkpoint_store.finish(database, contrib_job, run, contrib_version) is True

    # 2. Claim and finish the reassemble job (builds manifest + publishes version).
    reassemble_job = checkpoint_store.claim(database)
    assert reassemble_job is not None and reassemble_job["kind"] == "reassemble"
    union = checkpoint_store.union_for(database, reassemble_job)
    analysis = analyze(union, BM25Baseline())
    version = assemble_investigation(union, analysis)
    assert checkpoint_store.finish(database, reassemble_job, union, version) is True

    with checkpoint_store.connection(database) as conn:
        inv = conn.execute(
            "SELECT current_version_record_id, applied_job_id FROM investigations WHERE id = %s",
            (inv_id,),
        ).fetchone()
        rec_id = inv["current_version_record_id"]
        job_row = conn.execute(
            "SELECT assembly_manifest FROM investigation_jobs WHERE id = %s",
            (inv["applied_job_id"],),
        ).fetchone()
        manifest = job_row["assembly_manifest"]
        assert len(manifest["contributions"]) == 1
        for art in artifacts:
            assert (
                str(principal_id)
                in manifest["artifacts"][art.version_id]["contributor_principal_ids"]
            )
        art_count = conn.execute(
            "SELECT count(*) AS n FROM artifact_versions WHERE version_id = ANY(%s)",
            ([a.version_id for a in artifacts],),
        ).fetchone()["n"]
        assert art_count == len(artifacts)
    return inv_id, rec_id, union, version


def test_external_url_policy_accepts_diverse_public_sources_and_rejects_unsafe_urls():
    valid_urls = [
        X_FINE_URL,
        "https://www.gov.uk/government/news/example-notice",
        X_APPEAL_URL,
        "https://www.nature.com/articles/s41586-026-00001-0",
        "https://www.data.gouv.fr/fr/datasets/example-open-data/",
    ]
    for url in valid_urls:
        assert is_public_external_url(url) is True
        assert EXTERNAL_PUBLIC_WEB.accepts_seed(url) is True
        pol = external_url_policy(url)
        assert pol.respect_robots_txt is True
        assert pol.min_request_interval_seconds >= 2.0
        assert pol.permits(url) is True

    unsafe_urls = [
        "http://digital-strategy.ec.europa.eu/en/news/a",
        "https://127.0.0.1/admin",
        "https://2130706433/admin",
        "https://127.1/admin",
        "https://[::1]/admin",
        "https://localhost/secret",
        "https://sub.localhost/secret",
        "https://internal.local/doc",
        "https://foo.local./doc",
        "https://svc.internal/doc",
        "https://eco-lanceur.example/doc.html",
        "https://example.com/doc",
        "https://sub.example.com/doc",
        "https://a.b.example.net/doc",
        "https://news.example.org/doc",
        "https://example.com./doc",
        "https://service.test/doc",
        "https://home.arpa/status",
        "https://router.home.arpa/status",
        "https://www.gov.uk./government/news/example",
        "https://-bad.europa.eu/doc",
        "https://bad-.europa.eu/doc",
        "https://a..b.europa.eu/doc",
        "https://user:pass" + "@" + "digital-strategy.ec.europa.eu/en/news/a",
        "https://digital-strategy.ec.europa.eu/en/news/a?token=secret",
        "https://digital-strategy.ec.europa.eu/en/news/a#frag",
        "https://digital-strategy.ec.europa.eu:8443/en/news/a",
    ]
    for url in unsafe_urls:
        assert is_public_external_url(url) is False, f"expected unsafe URL to fail: {url}"
        assert EXTERNAL_PUBLIC_WEB.accepts_seed(url) is False
        with pytest.raises(ValueError):
            external_url_policy(url)


@dataclass(frozen=True)
class _ControlledHttpsBoundary(NetworkBoundary):
    """Test-only loopback HTTPS boundary for controlled HTTP fixture integration tests.

    Routes a single controlled host name to ``127.0.0.1:<port>`` with an ephemeral self-signed
    TLS certificate so the real ``collect()`` / ``fetch.py`` / ``robots.txt`` / ``extract_html()``
    pipeline runs end-to-end without touching the public internet.
    """

    ssl_context: ssl.SSLContext

    def connector(self, *, limit: int = 8) -> aiohttp.TCPConnector:
        return aiohttp.TCPConnector(
            resolver=self.resolver,
            use_dns_cache=False,
            socket_factory=self._socket_factory,
            ssl=self.ssl_context,
            limit=limit,
        )


def _ephemeral_tls_pair(tmp_path, host: str) -> tuple[ssl.SSLContext, ssl.SSLContext]:
    cert = tmp_path / "fixture.crt"
    key = tmp_path / "fixture.key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-days",
            "1",
            "-nodes",
            "-subj",
            f"/CN={host}",
            "-addext",
            f"subjectAltName=DNS:{host}",
        ],
        check=True,
        capture_output=True,
    )
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(certfile=str(cert), keyfile=str(key))
    client_ctx = ssl.create_default_context(cafile=str(cert))
    return server_ctx, client_ctx


@pytest.mark.integration
def test_collector_to_publication_two_contributors_attribution_and_self_review_refusal(
    database, tmp_path
):
    """Controlled local HTTPS fixture test (NOT a live internet fetch).

    Exercises the full application path: real ``collect()`` over loopback HTTPS with ``robots.txt``
    and HTML extraction -> ``checkpoint_store.intake`` (Contributor A) + ``contribute``
    (Contributor B) -> ``claim``/``finish`` -> ``union_for``/``finish`` -> supplier attribution
    check -> self-review refusal for both suppliers -> independent reviewer acceptance ->
    ``export_catalog()``.
    """
    database = _mark_hosted(database)
    host = "dsa-fixture.europa.eu"
    url_a = f"https://{host}/en/news/commission-fines-platform-dsa"
    url_b = f"https://{host}/en/news/platform-appeal-general-court-dsa"
    pages = {
        "/robots.txt": (b"User-agent: *\nAllow: /\n", "text/plain"),
        "/en/news/commission-fines-platform-dsa": (
            (
                b"<html><head><title>Commission fines platform under Digital Services Act</title>"
                b'<meta property="article:published_time" content="2025-12-05T10:00:00Z">'
                b"</head><body><main><article>"
                b"<p>The European Commission fined the platform 120 million euros under the "
                b"Digital Services Act for deceptive blue checkmark design and missing "
                b"researcher data access.</p>"
                b"</article></main></body></html>"
            ),
            "text/html; charset=utf-8",
        ),
        "/en/news/platform-appeal-general-court-dsa": (
            (
                b"<html><head><title>Platform appeals Digital Services Act penalty</title>"
                b'<meta property="article:published_time" content="2026-02-20T12:00:00Z">'
                b"</head><body><main><article>"
                b"<p>The platform filed an appeal at the EU General Court challenging the "
                b"European Commission 120 million euros Digital Services Act fine and deceptive "
                b"blue checkmark design findings.</p>"
                b"</article></main></body></html>"
            ),
            "text/html; charset=utf-8",
        ),
    }

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            entry = pages.get(self.path)
            if entry is None:
                self.send_response(404)
                self.end_headers()
                return
            body, ctype = entry
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server_ctx, client_ctx = _ephemeral_tls_pair(tmp_path, host)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.socket = server_ctx.wrap_socket(server.socket, server_side=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    principal_a, principal_b, principal_c = uuid4(), uuid4(), uuid4()
    try:
        boundary = _ControlledHttpsBoundary(
            kind=ConnectorKind.PUBLIC,
            resolver=_StaticResolver(
                {host: (ipaddress.IPv4Address("127.0.0.1"), server.server_port)}
            ),
            address_allowed=lambda addr, port: (
                addr == ipaddress.IPv4Address("127.0.0.1") and port == server.server_port
            ),
            ssl_context=client_ctx,
        )

        # 1. Provision three verified human principals: A (supplier 1), B (supplier 2),
        #    and C (independent reviewer).
        with checkpoint_store.connection(database) as conn:
            for pid in (principal_a, principal_b, principal_c):
                conn.execute(
                    "INSERT INTO principals (id, kind, enabled, identity_verified) "
                    "VALUES (%s, 'human', true, true)",
                    (pid,),
                )
            accepted_a = checkpoint_store.intake(
                conn,
                ReportSubmission(
                    collection_id=EXTERNAL_PUBLIC_WEB.name,
                    submitted_url=url_a,
                    excerpt="private note from contributor A",
                    contributor=ContributorContext(
                        session_ref=f"sess_{uuid4().hex[:12]}", language="en"
                    ),
                    idempotency_key=f"idem-{uuid4().hex[:16]}",
                ),
                database.receipt_signing_key.get_secret_value(),
                attribution=BootstrapAttribution(
                    kind="hosted_identity",
                    contributor_principal_id=principal_a,
                    attributed_by_principal_id=principal_a,
                ),
                hosted_profile=EXTERNAL_PUBLIC_WEB,
            )
            inv_id = conn.execute(
                "SELECT report_id FROM receipts WHERE id = %s",
                (accepted_a.receipt_id,),
            ).fetchone()["report_id"]
            conn.commit()

        # 2. Claim and collect Contributor A's page through the real collector.
        job_a = checkpoint_store.claim(database)
        assert job_a is not None and job_a["kind"] == "contribution"
        req_a = AcquisitionRequest.model_validate(job_a["request"])
        pol_a = external_url_policy(
            req_a.seed_url,
            policy_id=EXTERNAL_PUBLIC_WEB.policy.policy_id,
            version=EXTERNAL_PUBLIC_WEB.policy.version,
            min_request_interval_seconds=0.0,
        )
        run_a = asyncio.run(
            collect(req_a, sources={pol_a.policy_id: FeedSource(pol_a)}, boundary=boundary)
        )
        assert len(run_a.artifacts) == 1
        ver_a = assemble_investigation(run_a, analyze(run_a, BM25Baseline()))
        assert checkpoint_store.finish(database, job_a, run_a, ver_a) is True

        # 3. Contributor B adds a second distinct source to the same investigation.
        with checkpoint_store.connection(database) as conn:
            checkpoint_store.contribute(
                conn,
                inv_id,
                ReportSubmission(
                    collection_id=EXTERNAL_PUBLIC_WEB.name,
                    submitted_url=url_b,
                    excerpt="private note from contributor B",
                    contributor=ContributorContext(
                        session_ref=f"sess_{uuid4().hex[:12]}", language="en"
                    ),
                    idempotency_key=f"idem-{uuid4().hex[:16]}",
                ),
                database.receipt_signing_key.get_secret_value(),
                attribution=BootstrapAttribution(
                    kind="hosted_identity",
                    contributor_principal_id=principal_b,
                    attributed_by_principal_id=principal_b,
                ),
                hosted_profile=EXTERNAL_PUBLIC_WEB,
            )
            conn.commit()

        # 4. Claim and collect Contributor B's page through the real collector.
        job_b = checkpoint_store.claim(database)
        assert job_b is not None and job_b["kind"] == "contribution"
        req_b = AcquisitionRequest.model_validate(job_b["request"])
        pol_b = external_url_policy(
            req_b.seed_url,
            policy_id=EXTERNAL_PUBLIC_WEB.policy.policy_id,
            version=EXTERNAL_PUBLIC_WEB.policy.version,
            min_request_interval_seconds=0.0,
        )
        run_b = asyncio.run(
            collect(req_b, sources={pol_b.policy_id: FeedSource(pol_b)}, boundary=boundary)
        )
        assert len(run_b.artifacts) == 1
        ver_b = assemble_investigation(run_b, analyze(run_b, BM25Baseline()))
        assert checkpoint_store.finish(database, job_b, run_b, ver_b) is True

        # 5. Claim and finish reassembly across both contributions.
        reassemble_job = checkpoint_store.claim(database)
        assert reassemble_job is not None and reassemble_job["kind"] == "reassemble"
        union = checkpoint_store.union_for(database, reassemble_job)
        union_version = assemble_investigation(union, analyze(union, BM25Baseline()))
        assert checkpoint_store.finish(database, reassemble_job, union, union_version) is True
        assert len(union_version.relationships) >= 1
    finally:
        server.shutdown()
        server.server_close()

    art_a = run_a.artifacts[0]
    art_b = run_b.artifacts[0]
    rel = union_version.relationships[0]

    # 6. Verify supplier attribution, self-review refusal for A and B, and independent review by C.
    with checkpoint_store.connection(database) as conn:
        inv_row = conn.execute(
            """SELECT id, current_version_record_id, applied_job_id
               FROM investigations WHERE id = %s""",
            (inv_id,),
        ).fetchone()
        attributions = checkpoint_store.load_attributions(conn, inv_id, inv_row["applied_job_id"])
        assert len(attributions.contribution_ids) == 2
        assert attributions.artifact_contributors[art_a.version_id] == frozenset({principal_a})
        assert attributions.artifact_contributors[art_b.version_id] == frozenset({principal_b})

        with pytest.raises(ReviewError) as exc_a:
            _check_input_authority(conn, checkpoint_store, inv_row, principal_a, rel)
        assert exc_a.value.status == 403
        assert "Self-review" in exc_a.value.detail

        with pytest.raises(ReviewError) as exc_b:
            _check_input_authority(conn, checkpoint_store, inv_row, principal_b, rel)
        assert exc_b.value.status == 403
        assert "Self-review" in exc_b.value.detail

        # Independent third reviewer C supplied neither endpoint and is allowed.
        _check_input_authority(conn, checkpoint_store, inv_row, principal_c, rel)

        # 7. Export through the generalized publication contract.
        catalog = export_catalog(
            conn,
            CatalogApproval(
                investigations=[
                    InvestigationApproval(
                        slug="controlled-https-two-contributors",
                        title="DSA enforcement and General Court appeal",
                        question="How do the penalty decision and appeal relate?",
                        summary="Controlled HTTPS fixture test linking two contributed pages.",
                        versions=[
                            VersionApproval(
                                record_id=inv_row["current_version_record_id"],
                                sources=[
                                    SourceApproval(
                                        url=url_a,
                                        publisher="European Commission",
                                        source_type="institutional",
                                        jurisdiction="EU",
                                        license_name="CC BY 4.0",
                                        license_url="https://creativecommons.org/licenses/by/4.0/",
                                        redistribution="excerpts_allowed",
                                    ),
                                    SourceApproval(
                                        url=url_b,
                                        publisher="European Commission",
                                        source_type="institutional",
                                        jurisdiction="EU",
                                        license_name="CC BY 4.0",
                                        license_url="https://creativecommons.org/licenses/by/4.0/",
                                        redistribution="excerpts_allowed",
                                    ),
                                ],
                                relationship_ids=[rel.relationship_id],
                            )
                        ],
                    )
                ]
            ),
            {},
        )
        assert catalog["contract"] == "civiscope-publication-1"
        exported_inv = catalog["investigations"][0]
        assert len(exported_inv["versions"][0]["sources"]) == 2
        assert len(exported_inv["versions"][0]["relationships"]) == 1
        assert "private note" not in str(catalog)


@pytest.mark.integration
def test_govuk_and_two_external_eu_dsa_investigations_export_cleanly(database):
    database = _mark_hosted(database)
    gov_art = _artifact(
        "https://www.gov.uk/government/news/uk-drought-status-update",
        "UK drought status update",
        "Water companies confirmed regional drought measures remain in effect.",
        GOVUK_NEWS.policy,
    )
    _, gov_rec, _, _ = _persist_via_application_path(
        database, profile=GOVUK_NEWS, artifacts=[gov_art]
    )

    x_fine = _artifact(
        X_FINE_URL,
        "Commission fines X €120 million under the Digital Services Act",
        "The breaches include the deceptive design of its blue checkmark and "
        "failure to provide researcher data access.",
        EXTERNAL_PUBLIC_WEB.policy,
    )
    x_plan = _artifact(
        X_PLAN_URL,
        "Commission accepts X action plan",
        "X will give eligible researchers effective access to public data and "
        "improve its advertising repository.",
        EXTERNAL_PUBLIC_WEB.policy,
        discovery=DiscoveryMethod.HYPERLINK,
    )
    x_appeal = _artifact(
        X_APPEAL_URL,
        "Social platform X challenges €120m EU fine",
        "X filed an appeal at the EU General Court challenging the €120 million DSA penalty.",
        EXTERNAL_PUBLIC_WEB.policy,
        discovery=DiscoveryMethod.HYPERLINK,
    )
    _, x_rec, _, x_ver = _persist_via_application_path(
        database, profile=EXTERNAL_PUBLIC_WEB, artifacts=[x_fine, x_plan, x_appeal]
    )
    x_ec_rel = [
        r.relationship_id
        for r in x_ver.relationships
        if {r.source_version_id, r.target_version_id} == {x_fine.version_id, x_plan.version_id}
    ]
    assert len(x_ec_rel) >= 1

    tt_design = _artifact(
        TT_DESIGN_URL,
        "Commission preliminarily finds TikTok addictive design breaches DSA",
        "Infinite scroll, autoplay and push notifications fuel compulsive scrolling.",
        EXTERNAL_PUBLIC_WEB.policy,
    )
    tt_dpa = _artifact(
        TT_DPA_URL,
        "Digital Policy Alert: TikTok For You feed preliminary findings",
        "On 6 November 2026, the European Commission issued preliminary findings on TikTok.",
        EXTERNAL_PUBLIC_WEB.policy,
        discovery=DiscoveryMethod.HYPERLINK,
    )
    _, tt_rec, _, _ = _persist_via_application_path(
        database, profile=EXTERNAL_PUBLIC_WEB, artifacts=[tt_design, tt_dpa]
    )

    approval = CatalogApproval(
        investigations=[
            InvestigationApproval(
                slug="uk-drought-update",
                title="UK drought status update",
                question="What drought measures are active?",
                summary="Backward-compatible GOV.UK case.",
                versions=[
                    VersionApproval(
                        record_id=gov_rec,
                        source_urls=[gov_art.source_url],
                        relationship_ids=[],
                    )
                ],
            ),
            InvestigationApproval(
                slug="eu-dsa-x-enforcement",
                title="EU DSA enforcement against X",
                question="What did the EC decide and what is on appeal?",
                summary="EC fine and action plan (CC BY 4.0) with link-only appeal coverage.",
                versions=[
                    VersionApproval(
                        record_id=x_rec,
                        sources=[
                            SourceApproval(
                                url=x_fine.source_url,
                                publisher="European Commission (DG CNECT)",
                                source_type="institutional",
                                jurisdiction="EU",
                                license_name=CC_BY_4,
                                license_url=EC_LEGAL,
                                redistribution="excerpts_allowed",
                            ),
                            SourceApproval(
                                url=x_plan.source_url,
                                publisher="European Commission (DG CNECT)",
                                source_type="institutional",
                                jurisdiction="EU",
                                license_name=CC_BY_4,
                                license_url=EC_LEGAL,
                                redistribution="excerpts_allowed",
                            ),
                            SourceApproval(
                                url=x_appeal.source_url,
                                publisher="EU Perspectives",
                                source_type="journalistic",
                                jurisdiction="EU",
                                license_name="All rights reserved (link-only reference)",
                                redistribution="link_only",
                            ),
                        ],
                        relationship_ids=x_ec_rel,
                    )
                ],
            ),
            InvestigationApproval(
                slug="eu-dsa-tiktok-design-minors",
                title="EU DSA preliminary findings on TikTok",
                question="What are the 2026 preliminary DSA findings on TikTok?",
                summary="EC addictive design findings (CC BY 4.0) with link-only tracker.",
                versions=[
                    VersionApproval(
                        record_id=tt_rec,
                        sources=[
                            SourceApproval(
                                url=tt_design.source_url,
                                publisher="European Commission (DG CNECT)",
                                source_type="institutional",
                                jurisdiction="EU",
                                license_name=CC_BY_4,
                                license_url=EC_LEGAL,
                                redistribution="excerpts_allowed",
                            ),
                            SourceApproval(
                                url=tt_dpa.source_url,
                                publisher="Digital Policy Alert",
                                source_type="civil_society",
                                jurisdiction="INTL",
                                redistribution="link_only",
                            ),
                        ],
                        relationship_ids=[],
                    )
                ],
            ),
        ]
    )

    with checkpoint_store.connection(database) as conn:
        catalog = export_catalog(conn, approval, {}, fictional=False)
    assert catalog["contract"] == "civiscope-publication-1"
    assert len(catalog["investigations"]) == 3

    gov_src = catalog["investigations"][0]["versions"][0]["sources"][0]
    assert gov_src["publisher"] == "GOV.UK"
    assert gov_src["license_name"] == "Open Government Licence v3.0"
    assert gov_src["redistribution"] == "excerpts_allowed"

    x_out = catalog["investigations"][1]["versions"][0]
    by_url = {s["url"]: s for s in x_out["sources"]}
    assert by_url[x_fine.source_url]["redistribution"] == "excerpts_allowed"
    assert by_url[x_appeal.source_url]["redistribution"] == "link_only"
    assert len(x_out["relationships"]) == len(x_ec_rel)
    assert "private citizen note" not in str(catalog)


@pytest.mark.integration
def test_negative_publication_gates_enforce_rights_provenance_offsets_and_approval(database):
    database = _mark_hosted(database)
    x_fine = _artifact(
        X_FINE_URL,
        "Commission fines X €120 million under the Digital Services Act",
        "The breaches include the deceptive design of its blue checkmark and "
        "failure to provide researcher data access.",
        EXTERNAL_PUBLIC_WEB.policy,
    )
    appeal_body = (
        "X filed an appeal at the EU General Court challenging the €120 million "
        "Digital Services Act penalty and blue checkmark ruling."
    )
    x_appeal = _artifact(
        X_APPEAL_URL,
        "Social platform X challenges €120m EU fine",
        appeal_body,
        EXTERNAL_PUBLIC_WEB.policy,
        discovery=DiscoveryMethod.HYPERLINK,
    )
    _, x_rec, _, x_ver = _persist_via_application_path(
        database, profile=EXTERNAL_PUBLIC_WEB, artifacts=[x_fine, x_appeal]
    )
    rel_ids = [r.relationship_id for r in x_ver.relationships]
    assert len(rel_ids) >= 1

    with checkpoint_store.connection(database) as conn:
        # 1. Bare source_urls on non-GOV.UK source refused
        bare_v = VersionApproval(
            record_id=x_rec, source_urls=[x_fine.source_url], relationship_ids=[]
        )
        with pytest.raises(PublicationRefusal, match="explicit SourceApproval"):
            export_catalog(
                conn,
                CatalogApproval(
                    investigations=[
                        InvestigationApproval(
                            slug="neg-bare",
                            title="Neg",
                            question="Q?",
                            summary="S.",
                            versions=[bare_v],
                        )
                    ]
                ),
                {},
            )

        # 2. excerpts_allowed without license_name refused
        nolicense_v = VersionApproval(
            record_id=x_rec,
            sources=[
                SourceApproval(
                    url=x_fine.source_url, publisher="EC", redistribution="excerpts_allowed"
                )
            ],
            relationship_ids=[],
        )
        with pytest.raises(PublicationRefusal, match="requires an explicit license_name"):
            export_catalog(
                conn,
                CatalogApproval(
                    investigations=[
                        InvestigationApproval(
                            slug="neg-lic",
                            title="Neg",
                            question="Q?",
                            summary="S.",
                            versions=[nolicense_v],
                        )
                    ]
                ),
                {},
            )

        # 3. Verbatim quote from link_only source refused
        link_v = VersionApproval(
            record_id=x_rec,
            sources=[
                SourceApproval(
                    url=x_fine.source_url,
                    publisher="EC",
                    license_name="CC BY 4.0",
                    redistribution="excerpts_allowed",
                ),
                SourceApproval(
                    url=x_appeal.source_url, publisher="EU Perspectives", redistribution="link_only"
                ),
            ],
            relationship_ids=rel_ids,
        )
        with pytest.raises(PublicationRefusal, match="cannot redistribute verbatim quote"):
            export_catalog(
                conn,
                CatalogApproval(
                    investigations=[
                        InvestigationApproval(
                            slug="neg-link",
                            title="Neg",
                            question="Q?",
                            summary="S.",
                            versions=[link_v],
                        )
                    ]
                ),
                {},
            )

        # 4. Verbatim overlap with link_only text refused across ALL exported editorial fields
        #    (summary, title, question, correction note, and punctuated/short <60-char variants).
        summary_leak_v = VersionApproval(
            record_id=x_rec,
            sources=[
                SourceApproval(
                    url=x_appeal.source_url, publisher="EU Perspectives", redistribution="link_only"
                ),
            ],
            relationship_ids=[],
        )
        # 4a. Summary exact copy
        with pytest.raises(PublicationRefusal, match="investigation summary overlaps verbatim"):
            export_catalog(
                conn,
                CatalogApproval(
                    investigations=[
                        InvestigationApproval(
                            slug="neg-summary-leak",
                            title="Neg",
                            question="Q?",
                            summary=appeal_body,
                            versions=[summary_leak_v],
                        )
                    ]
                ),
                {},
            )
        # 4b. Summary punctuation/case tweak and <60 chars (>= 8 normalized words)
        short_tweaked = "X filed an appeal at the EU General Court!"
        assert len(short_tweaked) < 60
        with pytest.raises(PublicationRefusal, match="investigation summary overlaps verbatim"):
            export_catalog(
                conn,
                CatalogApproval(
                    investigations=[
                        InvestigationApproval(
                            slug="neg-summary-tweaked",
                            title="Neg",
                            question="Q?",
                            summary=f"Note: {short_tweaked}",
                            versions=[summary_leak_v],
                        )
                    ]
                ),
                {},
            )
        # 4c. Title overlap
        with pytest.raises(PublicationRefusal, match="investigation title overlaps verbatim"):
            export_catalog(
                conn,
                CatalogApproval(
                    investigations=[
                        InvestigationApproval(
                            slug="neg-title-leak",
                            title="X filed an appeal at the EU General Court",
                            question="Q?",
                            summary="Neutral editorial summary.",
                            versions=[summary_leak_v],
                        )
                    ]
                ),
                {},
            )
        # 4d. Question overlap
        with pytest.raises(PublicationRefusal, match="investigation question overlaps verbatim"):
            export_catalog(
                conn,
                CatalogApproval(
                    investigations=[
                        InvestigationApproval(
                            slug="neg-question-leak",
                            title="Neg",
                            question="Did X filed an appeal at the EU General Court challenging?",
                            summary="Neutral editorial summary.",
                            versions=[summary_leak_v],
                        )
                    ]
                ),
                {},
            )
        # 4e. Correction note overlap
        corr_leak_v = VersionApproval(
            record_id=x_rec,
            sources=[
                SourceApproval(
                    url=x_appeal.source_url, publisher="EU Perspectives", redistribution="link_only"
                ),
            ],
            relationship_ids=[],
            corrections=[
                CorrectionApproval(
                    event_id=uuid4(),
                    note="Note: X filed an appeal at the EU General Court challenging the fine.",
                )
            ],
        )
        with pytest.raises(PublicationRefusal, match="correction note .* overlaps verbatim"):
            export_catalog(
                conn,
                CatalogApproval(
                    investigations=[
                        InvestigationApproval(
                            slug="neg-corr-leak",
                            title="Neg",
                            question="Q?",
                            summary="Neutral editorial summary.",
                            versions=[corr_leak_v],
                        )
                    ]
                ),
                {},
            )
        # 4f. Neutral factual summary referencing link_only source still succeeds
        neutral_ok = export_catalog(
            conn,
            CatalogApproval(
                investigations=[
                    InvestigationApproval(
                        slug="ok-link-only-neutral",
                        title="DSA appeal proceedings",
                        question="What legal challenge followed the EU DSA decision?",
                        summary="Independent reporting covered the platform's court challenge.",
                        versions=[summary_leak_v],
                    )
                ]
            ),
            {},
        )
        assert neutral_ok["investigations"][0]["versions"][0]["sources"][0]["redistribution"] == (
            "link_only"
        )

        # 4g. Unsafe license_url values refused
        for bad_lic in (
            "http://creativecommons.org/licenses/by/4.0/",
            "https://127.0.0.1/license",
            "https://sub.example.com/license",
            "https://foo.local/license",
            "https://creativecommons.org./licenses/by/4.0/",
            "https://creativecommons.org:8443/licenses/by/4.0/",
            "https://creativecommons.org/licenses/by/4.0/?v=4",
        ):
            bad_lic_v = VersionApproval(
                record_id=x_rec,
                sources=[
                    SourceApproval(
                        url=x_fine.source_url,
                        publisher="EC",
                        license_name="CC BY 4.0",
                        license_url=bad_lic,
                        redistribution="excerpts_allowed",
                    ),
                ],
                relationship_ids=[],
            )
            with pytest.raises(PublicationRefusal, match="license_url .* must be a normalized"):
                export_catalog(
                    conn,
                    CatalogApproval(
                        investigations=[
                            InvestigationApproval(
                                slug="neg-bad-lic",
                                title="Neg",
                                question="Q?",
                                summary="S.",
                                versions=[bad_lic_v],
                            )
                        ]
                    ),
                    {},
                )

        # 5. Unapproved relationship endpoint refused
        end_v = VersionApproval(
            record_id=x_rec,
            sources=[
                SourceApproval(
                    url=x_fine.source_url,
                    publisher="EC",
                    license_name="CC BY 4.0",
                    redistribution="excerpts_allowed",
                )
            ],
            relationship_ids=rel_ids,
        )
        with pytest.raises(PublicationRefusal, match="unapproved endpoint"):
            export_catalog(
                conn,
                CatalogApproval(
                    investigations=[
                        InvestigationApproval(
                            slug="neg-end",
                            title="Neg",
                            question="Q?",
                            summary="S.",
                            versions=[end_v],
                        )
                    ]
                ),
                {},
            )

    # 6. Fixture connector refused for live publication
    fix_art = _artifact(
        X_FINE_URL,
        "Fixture copy",
        "Fixture copy text.",
        EXTERNAL_PUBLIC_WEB.policy,
        connector=ConnectorKind.FIXTURE,
    )
    _, fix_rec, _, _ = _persist_via_application_path(
        database,
        profile=EXTERNAL_PUBLIC_WEB,
        artifacts=[fix_art],
        connector=ConnectorKind.FIXTURE,
    )
    with checkpoint_store.connection(database) as conn:
        fix_v = VersionApproval(
            record_id=fix_rec,
            sources=[
                SourceApproval(
                    url=fix_art.source_url,
                    publisher="EC",
                    license_name="CC BY 4.0",
                    redistribution="excerpts_allowed",
                )
            ],
            relationship_ids=[],
        )
        with pytest.raises(PublicationRefusal, match="requires connector 'public'"):
            export_catalog(
                conn,
                CatalogApproval(
                    investigations=[
                        InvestigationApproval(
                            slug="neg-fix",
                            title="Neg",
                            question="Q?",
                            summary="S.",
                            versions=[fix_v],
                        )
                    ]
                ),
                {},
            )

        # 7. Finished job output is immutable in PostgreSQL, and project_version refuses
        #    any citation quote/offset mismatch against stored evidence.
        row = conn.execute(
            """SELECT mv.version_record_id AS id, mv.investigation_id, mv.machine_version_id,
                      mv.version, j.result
               FROM machine_versions mv
               JOIN investigation_jobs j ON j.id = mv.job_id
               WHERE mv.version_record_id = %s""",
            (x_rec,),
        ).fetchone()
        bad_run = dict(row["result"])
        bad_artifacts = [dict(a) for a in bad_run["artifacts"]]
        bad_artifacts[0]["text"] = "X" * len(bad_artifacts[0]["text"])
        bad_run["artifacts"] = bad_artifacts
        with pytest.raises(psycopg.errors.RaiseException, match="is frozen"), conn.transaction():
            conn.execute(
                """UPDATE investigation_jobs SET result = %s
                   WHERE id = (
                       SELECT job_id FROM machine_versions WHERE version_record_id = %s
                   )""",
                (Jsonb(bad_run), x_rec),
            )
        off_v = VersionApproval(
            record_id=x_rec,
            sources=[
                SourceApproval(
                    url=x_fine.source_url,
                    publisher="EC",
                    license_name="CC BY 4.0",
                    redistribution="excerpts_allowed",
                ),
                SourceApproval(
                    url=x_appeal.source_url,
                    publisher="EU Perspectives",
                    license_name="CC BY 4.0",
                    redistribution="excerpts_allowed",
                ),
            ],
            relationship_ids=rel_ids,
        )
        bad_span = (
            x_ver.relationships[0]
            .supporting_spans[0]
            .model_copy(
                update={"quote": "X" * len(x_ver.relationships[0].supporting_spans[0].quote)}
            )
        )
        bad_rel = x_ver.relationships[0].model_copy(
            update={"supporting_spans": (bad_span, *x_ver.relationships[0].supporting_spans[1:])}
        )
        tampered_v = x_ver.model_copy(update={"relationships": (bad_rel, *x_ver.relationships[1:])})
        new_id = content_fingerprint("mv", tampered_v.own_id_material())
        tampered_v = tampered_v.model_copy(update={"machine_version_id": new_id})
        tampered_row = {
            **row,
            "machine_version_id": new_id,
            "version": tampered_v.model_dump(mode="json"),
        }
        with pytest.raises(PublicationRefusal, match="does not match stored evidence"):
            project_version(conn, tampered_row, off_v, None)
