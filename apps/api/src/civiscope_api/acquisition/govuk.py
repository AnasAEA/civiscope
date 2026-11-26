"""Configuration and acquisition profile for one reviewed live source: GOV.UK news and speeches.

Disabled by default. When explicitly enabled in development or test mode
(``LIVE_PILOT_ENABLED=true``) with an isolated pilot schema (``LIVE_PILOT_SCHEMA``), only
``GOVUK_PILOT_COLLECTION_ID`` and the single server-approved seed ``GOVUK_PILOT_SEED`` are
accepted. Clients, fetched pages and the discovery planner cannot select another origin, seed,
source policy or budget.

Live-pilot storage uses an operator-owned disposable PostgreSQL schema (``govuk_live_pilot_*``)
instead of runtime row deletions, so PR #57's immutable publication history and non-owner runtime
role privileges stay intact.

Checked on 2026-11-13 and re-verified on 2026-11-21: robots.txt allows these paths for generic
agents; Crown copyright material on GOV.UK is published under the Open Government Licence v3.0
unless otherwise stated; the Atom feed and the search API answer without authentication.
"""

import os
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

import psycopg
from alembic import command
from alembic.config import Config
from psycopg import sql

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.network import NetworkBoundary, public_boundary
from civiscope_api.acquisition.planner import (
    GapQueryPlanner,
    JsonSearchIndex,
    PlannedSource,
    Planner,
)
from civiscope_api.contracts import (
    AcquisitionBudget,
    AcquisitionRequest,
    ConnectorKind,
    DiscoveryEndpoint,
    InvestigationRunResult,
    OriginRule,
    SourcePolicy,
)

GOVUK_PILOT_COLLECTION_ID = "govuk-live-pilot"
LIVE_PILOT_SCHEMA_PREFIX = "govuk_live_pilot_"
# PostgreSQL truncates identifiers at NAMEDATALEN - 1 = 63 bytes; 17-char prefix + 46-char suffix.
LIVE_PILOT_SCHEMA_PATTERN = r"^govuk_live_pilot_[a-z0-9_]{6,46}$"
_LIVE_PILOT_SCHEMA_RE = re.compile(LIVE_PILOT_SCHEMA_PATTERN)
_ALEMBIC_INI = Path(__file__).resolve().parents[3] / "alembic.ini"
GOVUK_PILOT_SEED = (
    "https://www.gov.uk/government/speeches/"
    "russia-prioritises-disinformation-over-energy-ceasefire-uk-statement-to-the-osce"
)
GOVUK_FEED = "https://www.gov.uk/search/news-and-communications.atom"
GOVUK_PILOT_MAX_DEPTH = 2
GOVUK_PILOT_BUDGET = AcquisitionBudget(
    max_page_fetches=8,
    max_discovery_requests=3,
    max_elapsed_seconds=18,
    max_response_bytes=1_000_000,
    max_concurrency=2,
    max_retries_per_url=1,
)

GOVUK_POLICY = SourcePolicy(
    policy_id="govuk-news",
    version="2026-11-13",
    description="GOV.UK news stories and speeches, with the news Atom feed and search API.",
    reuse_purpose=(
        "Open Government Licence v3.0 with attribution. Controlled live pilot: stored only in a "
        "disposable schema the operator drops after the run; no page text is committed to the "
        "repository."
    ),
    allowed_origins=(
        OriginRule(
            scheme="https",
            host="www.gov.uk",
            path_prefixes=(
                "/government/news",
                "/government/speeches",
                "/search/news-and-communications.atom",
                "/api/search.json",
            ),
        ),
    ),
    discovery_endpoints=(DiscoveryEndpoint(url=GOVUK_FEED),),
    max_requests_per_host=40,
    min_request_interval_seconds=1.0,
)

GOVUK_INDEX = JsonSearchIndex(
    endpoint="https://www.gov.uk/api/search.json",
    fixed_params=(
        ("count", "10"),
        ("fields", "title,link,public_timestamp,description"),
        ("filter_content_purpose_supergroup", "news_and_communications"),
    ),
)


def is_govuk_pilot_seed(url: str | None) -> bool:
    """True only for the single server-approved GOV.UK pilot seed."""
    return url == GOVUK_PILOT_SEED


def is_isolated_live_pilot_schema(schema: str | None) -> bool:
    """True only for a dedicated disposable pilot schema name, never public or a shared schema."""
    return bool(schema and _LIVE_PILOT_SCHEMA_RE.fullmatch(schema))


def isolated_schema_url(database_url: str, schema: str) -> str:
    """Return ``database_url`` bound to ``schema`` via search_path."""
    if not is_isolated_live_pilot_schema(schema):
        raise ValueError(f"live pilot requires a dedicated {LIVE_PILOT_SCHEMA_PREFIX}* schema")
    parts = urlsplit(database_url)
    query = dict(parse_qsl(parts.query))
    query["options"] = f"-csearch_path={schema}"
    return urlunsplit(parts._replace(query=urlencode(query)))


def _grant_runtime_role(conn: psycopg.Connection, schema: str, runtime_role: str) -> None:
    """Grant the non-owner runtime privilege shape on one isolated pilot schema.

    No DELETE, no DDL and no schema ownership: matches the #57 runtime role contract.
    """
    role = sql.Identifier(runtime_role)
    schema_id = sql.Identifier(schema)
    conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema_id, role))
    for table in (
        "reports",
        "receipts",
        "contributions",
        "artifact_versions",
        "run_artifacts",
        "machine_versions",
        "corrections",
        "invitation_capabilities",
    ):
        conn.execute(
            sql.SQL("GRANT SELECT, INSERT ON {}.{} TO {}").format(
                schema_id, sql.Identifier(table), role
            )
        )
    for table in ("investigations", "investigation_jobs"):
        conn.execute(
            sql.SQL("GRANT SELECT, INSERT, UPDATE ON {}.{} TO {}").format(
                schema_id, sql.Identifier(table), role
            )
        )
    conn.execute(
        sql.SQL("GRANT UPDATE (revoked_at) ON {}.invitation_capabilities TO {}").format(
            schema_id, role
        )
    )
    for table in ("principals", "principal_permissions"):
        conn.execute(
            sql.SQL("GRANT SELECT, UPDATE (id) ON {}.{} TO {}").format(
                schema_id, sql.Identifier(table), role
            )
        )
    # Every connection checks that the database is neither hosted nor an open citizen platform
    # (hosted/environment.py), so it reads both markers.
    for table in ("database_environment", "platform_mode"):
        conn.execute(
            sql.SQL("GRANT SELECT ON {}.{} TO {}").format(schema_id, sql.Identifier(table), role)
        )


def provision_pilot_schema(
    owner_database_url: str,
    schema: str | None = None,
    *,
    runtime_role: str | None = None,
) -> tuple[str, str]:
    """Operator-only lifecycle step: create and migrate an isolated disposable pilot schema.

    Must run under the schema-owner/migration connection, never under the application runtime role.
    """
    from civiscope_api.settings import get_settings

    target = schema or f"{LIVE_PILOT_SCHEMA_PREFIX}{uuid4().hex[:12]}"
    isolated_url = isolated_schema_url(owner_database_url, target)
    with psycopg.connect(owner_database_url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(target)))

    alembic_cfg = Config(str(_ALEMBIC_INI))
    old_db_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = isolated_url
    try:
        get_settings.cache_clear()
        command.upgrade(alembic_cfg, "head")
    except Exception:
        with psycopg.connect(owner_database_url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(target)))
        raise
    finally:
        if old_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old_db_url
        get_settings.cache_clear()

    if runtime_role is not None:
        with psycopg.connect(owner_database_url) as conn:
            _grant_runtime_role(conn, target, runtime_role)
    return target, isolated_url


def drop_pilot_schema(owner_database_url: str, schema: str) -> None:
    """Operator-only cleanup: drop one isolated pilot schema without touching shared schemas."""
    if not is_isolated_live_pilot_schema(schema):
        raise ValueError(
            f"refusing to drop non-pilot schema {schema!r}; expected {LIVE_PILOT_SCHEMA_PREFIX}*"
        )
    with psycopg.connect(owner_database_url, autocommit=True) as conn:
        conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))


def govuk_pilot_request(job_id: str, report_id: str, seed_url: str) -> AcquisitionRequest:
    """Build the fixed server-bound acquisition request for the GOV.UK live pilot."""
    if not is_govuk_pilot_seed(seed_url):
        raise ValueError("the seed URL is not the approved GOV.UK pilot seed")
    return AcquisitionRequest(
        run_id=job_id,
        investigation_id=report_id,
        seed_url=GOVUK_PILOT_SEED,
        source_policy=GOVUK_POLICY.ref,
        max_depth=GOVUK_PILOT_MAX_DEPTH,
        budget=GOVUK_PILOT_BUDGET,
    )


def is_trusted_govuk_pilot_request(request: AcquisitionRequest) -> bool:
    """Verify a persisted job request matches the exact server-approved GOV.UK pilot profile."""
    if not is_govuk_pilot_seed(request.seed_url):
        return False
    expected = govuk_pilot_request(request.run_id, request.investigation_id, request.seed_url)
    return request == expected


def govuk_pilot_source(planner: Planner | None = None) -> PlannedSource:
    """Approved Atom feed discovery followed by bounded search-index queries."""
    return PlannedSource(GOVUK_POLICY, GOVUK_INDEX, planner or GapQueryPlanner())


async def collect_govuk_pilot(
    request: AcquisitionRequest,
    environment: str,
    *,
    live_pilot_enabled: bool = False,
    boundary: NetworkBoundary | None = None,
    planner: Planner | None = None,
) -> InvestigationRunResult:
    """Execute one bounded GOV.UK pilot collection over the public network boundary."""
    if environment not in ("development", "test") or not live_pilot_enabled:
        raise ValueError("the GOV.UK live pilot requires explicit development/test opt-in")
    if not is_trusted_govuk_pilot_request(request):
        raise ValueError("live pilot request differs from trusted GOV.UK pilot configuration")
    active_boundary = boundary or public_boundary()
    if active_boundary.kind is not ConnectorKind.PUBLIC:
        raise ValueError("the GOV.UK live pilot requires the public network boundary")
    return await collect(
        request,
        sources={GOVUK_POLICY.policy_id: govuk_pilot_source(planner)},
        boundary=active_boundary,
    )
