"""Configuration for one reviewed live source: GOV.UK news and communications.

Used only by the live feasibility experiment. It is not enabled by default anywhere, and adding it
to a deployment is a team decision (source and usage review, see docs/project/security-and-privacy).

Checked on 2026-11-13: robots.txt allows these paths for generic agents; the terms page states that
most content is Crown copyright published under the Open Government Licence; the Atom feed and the
search API answer without authentication.
"""

from civiscope_api.acquisition.planner import JsonSearchIndex
from civiscope_api.contracts import DiscoveryEndpoint, OriginRule, SourcePolicy

GOVUK_FEED = "https://www.gov.uk/search/news-and-communications.atom"

GOVUK_POLICY = SourcePolicy(
    policy_id="govuk-news",
    version="2026-11-13",
    description="GOV.UK news stories and speeches, with the news Atom feed and search API.",
    reuse_purpose=(
        "Open Government Licence v3.0 with attribution. Feasibility experiment: measurements and "
        "URLs only; no page text is stored in the repository."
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
