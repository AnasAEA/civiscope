"""Interstitials are reported as what they are and never stored as documents.

Positives are licensed vendor templates (``captured/``), pages that reproduce the structure of
real checks we captured (``structural/``) and synthetic ones with unrelated wording. Negative
controls are licensed publisher pages, structural copies of real ones (two of them articles about
blocking scrapers that quote a check page) and every HTML page of the authored corpora shipped with
the API.
"""

import json
from pathlib import Path

import pytest
from acq_support import SEED, A, collect_once, default_routes, page
from challenge_pages import (
    ANTI_BOT_ARTICLE_BODY,
    ANTI_BOT_ARTICLE_TITLE,
    CAPTURED,
    SHORT_NOTICE_BODY,
    SHORT_NOTICE_TITLE,
    STRUCTURAL,
    captcha_check,
    captured,
    interstitial,
    js_check,
    publisher_page,
    script_only_check,
    structural,
    unbranded_check,
)

import civiscope_api
from civiscope_api.acquisition.interstitial import (
    MAX_VISIBLE_CHARS,
    InterstitialKind,
    classify_interstitial,
)
from civiscope_api.contracts import (
    CoverageLimitationCode,
    ExtractionStatus,
    FetchStatus,
    InvestigationRunResult,
    RunStatus,
)
from civiscope_api.gaps.contracts import TRIED, AttemptOutcome
from civiscope_api.gaps.rules import WHY

HTML = {"Content-Type": "text/html; charset=utf-8"}
TARGET = f"{A}/news/council-statement"


def _listed(directory: Path, kind: str) -> list[Path]:
    manifest = json.loads((directory / "manifest.json").read_text())
    return sorted(
        directory / m["file"] for m in manifest if m["kind"] == kind and m["file"].endswith(".html")
    )


REAL_CHECKS = _listed(CAPTURED, "access_check") + _listed(STRUCTURAL, "access_check")
REAL_GENUINE = _listed(CAPTURED, "genuine") + _listed(STRUCTURAL, "genuine")
CORPUS_PAGES = sorted((Path(civiscope_api.__file__).parent / "fixtures").glob("*/*.html"))
JS_TEXT = "Nous vérifions que votre navigateur peut accéder au site en toute sécurité."


def acquisition_for(result: InvestigationRunResult, url: str):
    return next(a for a in result.acquisitions if a.requested_url == url)


def stored_text(result: InvestigationRunResult) -> str:
    return "\n".join(artifact.text for artifact in result.artifacts)


def served(body: bytes | str, status: int = 200):
    return (status, HTML, body)


# --- the classifier on real pages --------------------------------------------------------------


def _ids(path: Path) -> str:
    return f"{path.parent.name}/{path.name}"


def test_both_fixture_sets_are_present() -> None:
    assert len(REAL_CHECKS) == 6 and len(REAL_GENUINE) == 7


@pytest.mark.parametrize("path", REAL_CHECKS, ids=_ids)
def test_real_access_checks_are_recognised(path: Path) -> None:
    found = classify_interstitial(path.read_bytes())
    assert found is not None and found.kind is InterstitialKind.ACCESS_CHECK, found


@pytest.mark.parametrize("path", REAL_GENUINE, ids=_ids)
def test_publisher_pages_are_not_interstitials(path: Path) -> None:
    # Includes two articles on blocking scrapers that quote a check page.
    assert classify_interstitial(path.read_bytes()) is None


@pytest.mark.parametrize("path", CORPUS_PAGES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_authored_corpus_pages_are_not_access_checks(path: Path) -> None:
    found = classify_interstitial(path.read_bytes())
    if "source-cassee" in path.name:
        # The corpus's deliberate subscriber walls: a password form, not a check.
        assert found is not None and found.kind is InterstitialKind.SIGN_IN
    else:
        assert found is None


@pytest.mark.parametrize("render", [js_check, captcha_check, unbranded_check])
def test_synthetic_checks_with_unrelated_wording_are_recognised(render) -> None:
    found = classify_interstitial(render(1).encode())
    assert found is not None and found.kind is InterstitialKind.ACCESS_CHECK


def test_an_article_quoting_check_wording_on_a_bare_page_is_not_a_check() -> None:
    # No template, no links and a script: only the amount of visible text tells it apart.
    body = ANTI_BOT_ARTICLE_BODY * 2
    bare = (
        f"<!doctype html><html lang='fr'><head><title>{ANTI_BOT_ARTICLE_TITLE}</title>"
        "<script>window.stats=1</script></head><body>"
        f"<h1>{ANTI_BOT_ARTICLE_TITLE}</h1>{body}</body></html>"
    )
    assert len(" ".join(body.split())) > MAX_VISIBLE_CHARS
    assert classify_interstitial(bare.encode()) is None


def test_a_short_linkless_page_that_asks_nothing_of_the_client_is_kept() -> None:
    # The authored corpus is full of these. A check with no script, form or refresh could not
    # be passed by anyone, so the classifier does not try to catch one: see the contract doc.
    notice = (
        "<html lang='fr'><head><title>Avis</title></head><body><h2>Contrôle en cours</h2>"
        "<p>Merci de patienter puis de recharger la page dans un moment.</p></body></html>"
    )
    assert classify_interstitial(notice.encode()) is None


def test_hidden_blocks_do_not_count_as_visible_text() -> None:
    hidden = "<div style='display: none'>" + "Please enable cookies. " * 80 + "</div>"
    check = (
        f"<html><body>{hidden}<p hidden>{'x' * 2000}</p><h1>Checking</h1>"
        "<script>location.reload()</script></body></html>"
    )
    found = classify_interstitial(check.encode())
    assert found is not None and found.visible_chars < 20


def test_json_data_blocks_are_not_scripts() -> None:
    data_only = (
        "<html><head><script type='application/json'>{\"a\": 1}</script></head>"
        "<body><p>Short page.</p></body></html>"
    )
    assert classify_interstitial(data_only.encode()) is None


# --- the collector -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "route",
    [
        interstitial(js_check),
        interstitial(captcha_check),
        interstitial(unbranded_check),
        served(structural("check-js-validation.html")),
        served(captured("crowdsec-captcha-template.html")),
    ],
    ids=["js", "captcha", "unbranded", "structural-js-validation", "captured-crowdsec"],
)
def test_http_200_access_checks_are_reported_and_not_stored(route) -> None:
    routes = default_routes()
    routes[TARGET] = route
    result, _ = collect_once(routes)

    checked = acquisition_for(result, TARGET)
    assert checked.fetch_status is FetchStatus.ACCESS_CHECK
    assert checked.extraction_status is ExtractionStatus.NOT_ATTEMPTED
    assert checked.artifact_version_id is None and checked.response.http_status == 200
    assert "access check instead of the document" in checked.failure.message
    assert JS_TEXT not in stored_text(result)
    assert "Browser Validation" not in stored_text(result)
    assert "security check" not in stored_text(result)
    assert result.status is RunStatus.PARTIAL
    fetch_failures = [
        item.detail
        for item in result.coverage_limitations
        if item.code is CoverageLimitationCode.FETCH_FAILURES
    ]
    assert fetch_failures and "met an access check" in fetch_failures[0]


def test_a_host_that_answers_with_a_check_is_not_asked_again() -> None:
    routes = default_routes()
    check = interstitial(js_check)
    for url in list(routes):
        if url.startswith(A) and url not in (SEED, f"{A}/robots.txt", f"{A}/news/feed.xml"):
            routes[url] = check
    result, site = collect_once(routes)

    town_a = [a for a in result.acquisitions if a.requested_url.startswith(A)]
    checked = [a for a in town_a if a.fetch_status is FetchStatus.ACCESS_CHECK]
    assert len(checked) >= 2
    requested_after_seed = [
        hit
        for hit in site.hits
        if hit.startswith(A)
        and hit.split("?")[0] not in (SEED, f"{A}/robots.txt", f"{A}/news/feed.xml")
    ]
    # Concurrent requests may already be on their way; nothing is sent after the answer.
    assert len(requested_after_seed) <= 3
    assert any("not requested" in a.failure.message for a in checked)
    assert result.budget.page_fetch_attempts == len(
        [hit for hit in site.paths() if hit not in ("/robots.txt", "/news/feed.xml")]
    )


def test_a_checked_seed_fails_the_run_without_artifacts() -> None:
    routes = default_routes()
    routes[SEED] = interstitial(js_check)
    result, site = collect_once(routes)
    assert result.status is RunStatus.FAILED and not result.artifacts
    assert result.acquisitions[0].fetch_status is FetchStatus.ACCESS_CHECK
    assert site.paths() == ["/robots.txt", "/news/water-notice"]


def test_a_403_access_check_is_not_reported_as_a_sign_in() -> None:
    routes = default_routes()
    routes[TARGET] = served(structural("check-403-refresh.html"), status=403)
    routes[f"{A}/news/test-method"] = (403, HTML, "<html><body><h1>Forbidden</h1></body></html>")
    routes[SEED] = page(
        "Water notice",
        "<p><a href='/news/council-statement'>Statement</a> and "
        "<a href='/news/test-method'>method</a>.</p>",
    )
    result, _ = collect_once(routes)
    assert acquisition_for(result, TARGET).fetch_status is FetchStatus.ACCESS_CHECK
    plain = acquisition_for(result, f"{A}/news/test-method")
    assert plain.fetch_status is FetchStatus.LOGIN_REQUIRED


def test_a_503_access_check_is_not_retried() -> None:
    routes = default_routes()
    routes[TARGET] = served(js_check(7), status=503)
    result, site = collect_once(routes, max_retries_per_url=2)
    checked = acquisition_for(result, TARGET)
    assert checked.fetch_status is FetchStatus.ACCESS_CHECK
    assert site.paths().count("/news/council-statement") == 1
    assert result.budget.retries == 0


def test_a_sign_in_wall_served_with_200_is_reported_as_login_required() -> None:
    wall = next(p for p in CORPUS_PAGES if "source-cassee" in p.name).read_bytes()
    routes = default_routes()
    routes[TARGET] = served(wall)
    result, _ = collect_once(routes)
    walled = acquisition_for(result, TARGET)
    assert walled.fetch_status is FetchStatus.LOGIN_REQUIRED
    assert "sign-in page instead of the document" in walled.failure.message


@pytest.mark.parametrize(
    "body",
    [script_only_check(3), structural("check-external-script.html")],
    ids=["synthetic", "structural-external-script"],
)
def test_a_script_only_200_page_stays_empty_and_says_why(body) -> None:
    # It could be a check or a page built by JavaScript; we cannot tell, so we do not guess.
    routes = default_routes()
    routes[TARGET] = served(body)
    result, _ = collect_once(routes)
    empty = acquisition_for(result, TARGET)
    assert (empty.fetch_status, empty.extraction_status) == (
        FetchStatus.FETCHED,
        ExtractionStatus.EMPTY,
    )
    assert "it may be an access check" in empty.failure.message


@pytest.mark.parametrize(
    "robots",
    [
        interstitial(js_check),
        served(structural("check-js-validation.html")),
        served(structural("check-403-refresh.html"), status=403),
    ],
    ids=["synthetic-200", "structural-200", "structural-403"],
)
def test_robots_txt_answered_with_a_check_keeps_the_collector_out(robots) -> None:
    routes = default_routes()
    routes[f"{A}/robots.txt"] = robots
    result, site = collect_once(routes)
    assert result.status is RunStatus.BLOCKED
    assert result.acquisitions[0].fetch_status is FetchStatus.BLOCKED_BY_ROBOTS
    assert site.paths() == ["/robots.txt"]
    notes = [
        item.detail
        for item in result.coverage_limitations
        if item.code is CoverageLimitationCode.DISCOVERY_UNAVAILABLE
    ]
    assert any("access check" in note for note in notes)


def test_a_feed_answered_with_a_check_is_noted_as_an_access_check() -> None:
    routes = default_routes()
    routes[f"{A}/news/feed.xml"] = interstitial(js_check)
    result, _ = collect_once(routes)
    notes = [
        item.detail
        for item in result.coverage_limitations
        if item.code is CoverageLimitationCode.DISCOVERY_UNAVAILABLE
    ]
    assert any("feed.xml" in note and "access check" in note for note in notes)


@pytest.mark.parametrize(
    "body",
    [
        publisher_page(TARGET, ANTI_BOT_ARTICLE_TITLE, ANTI_BOT_ARTICLE_BODY),
        publisher_page(TARGET, SHORT_NOTICE_TITLE, SHORT_NOTICE_BODY),
        structural("article-collection-en.html"),
        structural("article-collection-fr.html"),
        captured("govuk-news-short.html"),
    ],
    ids=["anti-bot-article", "short-notice", "article-en", "article-fr", "govuk-short"],
)
def test_genuine_pages_about_checks_or_very_short_ones_are_stored(body) -> None:
    routes = default_routes()
    routes[TARGET] = served(body)
    result, _ = collect_once(routes)
    kept = acquisition_for(result, TARGET)
    assert (kept.fetch_status, kept.extraction_status) == (
        FetchStatus.FETCHED,
        ExtractionStatus.EXTRACTED,
    )


# --- gap requests ------------------------------------------------------------------------------


def test_every_fetch_failure_has_an_attempt_outcome_and_wording() -> None:
    for status in FetchStatus:
        if status is FetchStatus.FETCHED:
            continue
        outcome = AttemptOutcome(status.value)
        assert outcome in TRIED and WHY[outcome]
    assert "access check" in WHY[AttemptOutcome.ACCESS_CHECK]
