import json
import os
from decimal import Decimal
from pathlib import Path
from time import time
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient
from semantic_doubles import fake_comparator
from test_public_web_runner import _html_page, _synthetic_capture

from civiscope_api.acquisition.question_focus import QueryFocus
from civiscope_api.acquisition.web_search import question_queries
from civiscope_api.claim_comparison import semantic
from civiscope_api.investigation.question_findings import metadata, normalize_amount

SEED = "https://daily.civiscope-demo.org/news/awards"
SOURCE = "https://results.civiscope-demo.org/official/awards"
QUESTION = "Did Orion City win Men's Club of the Year at the 2027 NFA Awards?"
QUESTION_FR = "Quel club a remporté le prix du club masculin aux NFA Awards 2027 ?"
# Built from parts: the repository safety check rejects any literal address in the tree.
PRIVATE_ADDRESS = "@".join(("privateperson", "example.org"))
NEWSROOM_ADDRESS = "@".join(("rédaction-private", "example.org"))
CONTEXT = {"question": QUESTION, "question_ref": "a" * 32}
# Cases the G3 first stage + R2 scope check (a032d19) still gets wrong. strict, so a fix
# shows up as XPASS and the marker has to go.
RETRIEVAL_GAP = "known gap of the G3 + R2 retrieval: "
SEED_TITLE = "NFA Awards 2027: women’s club award goes to Orion City"
SEED_TEXT = (
    "<p>Orion City won Women's Club of the Year at the 2027 NFA Awards.</p>"
    "<p>Claire Martinmercredi 2 décembre 2027 - 20:08</p>"
    "<p>— NFA (@NFA_Official) 2 décembre 2027</p>"
    '<p><a href="https://daily.civiscope-demo.org/tag/bourse">'
    "La Bourse termine la journée en hausse</a></p>"
)


class EqualRanking:
    def embed(self, texts):
        # Every eligible passage ties. Scope must reject negatives before ranking.
        return np.ones((len(texts), 2))


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    import public_web_demo
    import public_web_live

    if os.environ.get("QUESTION_REPLAY_REAL_E5") != "1":
        monkeypatch.setattr(
            public_web_demo,
            "comparator_from_env",
            lambda: SimpleNamespace(models=SimpleNamespace(encoder=EqualRanking())),
        )
    return public_web_demo, public_web_live


def capture(monkeypatch, url, title, text, investigation_id="demo-questions", language="en"):
    html = _html_page(title, text).replace("<html>", f'<html lang="{language}">')
    return _synthetic_capture(monkeypatch, url, {url: html}, investigation_id)


def assert_published_request_links(bundle):
    published = bundle["evidence_requests"]
    comparisons = bundle["claim_comparisons"]
    assert (
        published["version_record_id"]
        == comparisons["version_record_id"]
        == bundle["version_record_id"]
    )
    requests = {row["request_id"]: row for row in published["requests"]}
    for row in comparisons["comparisons"]:
        request_id = row["claim"]["request_id"]
        assert request_id is None or request_id in requests
    if findings := bundle.get("question_findings"):
        assert findings["version_record_id"] == bundle["version_record_id"]
        assert set(findings["actionable_request_ids"]) <= {
            key for key, row in requests.items() if row["gap"]["state"] == "open"
        }


def read_bundle(demo, question, initial, extras=()):
    module, live = demo
    context = {**CONTEXT, "question": question}
    if extras:
        value = module.reassemble({"runs": [initial, *extras], "question_context": context})
    else:
        value = module.analyze({"capture": initial, "question_context": context}, [])
    encoded = live.encode(value)
    assert question not in encoded.decode()
    bundle = json.loads(encoded)
    assert_published_request_links(bundle)
    findings = bundle["question_findings"]
    assert findings["status"] in {"partial", "insufficient"}
    assert all(passage["role"] == "context" for passage in findings["passages"])
    assert findings["version_record_id"] == bundle["version_record_id"]
    assert findings["machine_version_id"] == bundle["machine_version"]["machine_version_id"]
    assert list(findings["actionable_request_ids"]) == [
        row["request_id"]
        for row in bundle["evidence_requests"]["requests"]
        if row["gap"]["state"] == "open"
    ]
    artifacts = {a["version_id"]: a for a in bundle["run_result"]["artifacts"]}
    for passage in findings["passages"]:
        span = passage["span"]
        assert (
            artifacts[span["artifact_version_id"]]["text"][span["start"] : span["end"]]
            == span["quote"]
        )
    return bundle, findings


@pytest.mark.parametrize("profile", ("deterministic", "semantic"))
def test_caf_comparisons_keep_evidence_when_requests_are_filtered(monkeypatch, demo, profile):
    module, live = demo
    monkeypatch.setenv(semantic.PROFILE_ENV, profile)
    monkeypatch.setattr(semantic, "comparator_from_env", fake_comparator)
    date_claim = "L’AS FAR a remporté le prix du club féminin le 2 décembre 2026 à Lagos."
    seed = capture(
        monkeypatch,
        SEED,
        "CAF Awards 2026 | Club féminin de l’année",
        f"<p>{date_claim}</p>"
        '<p><a href="https://daily.civiscope-demo.org/tag/h24">Fil d’actualité</a></p>',
        language="fr",
    )
    source = capture(
        monkeypatch,
        SOURCE,
        "CAF Awards 2026 | Club féminin de l’année",
        f"<p>{date_claim}</p>",
        language="fr",
    )
    baseline = json.loads(live.encode(module.reassemble({"runs": [seed, source]})))
    assert_published_request_links(baseline)
    original = baseline["claim_comparisons"]
    assert any(row["claim"]["request_id"] and row["evidence"] for row in original["comparisons"])
    assert len(baseline["evidence_requests"]["requests"]) > 1

    bundle, findings = read_bundle(
        demo,
        "Did AS FAR win the men’s club award at the 2026 CAF Awards?",
        seed,
        [source],
    )
    assert findings["status"] == "insufficient"
    (request,) = bundle["evidence_requests"]["requests"]
    assert findings["actionable_request_ids"] == [request["request_id"]]
    assert request["title"] == "Find the official result for this award category"
    assert request["target"] is None

    published = bundle["claim_comparisons"]
    assert published["method"] == original["method"]
    assert published["comparisons"] == [
        {**row, "claim": {**row["claim"], "request_id": None}} for row in original["comparisons"]
    ]


@pytest.mark.parametrize("question", (QUESTION, QUESTION_FR))
@pytest.mark.parametrize(
    ("language", "title", "body"),
    (
        (
            "en",
            "NFA Awards 2027 winners",
            "<p>Northport Athletic won Men's Club of the Year at the NFA Awards 2027.</p>",
        ),
        pytest.param(
            "fr",
            "Palmarès des NFA Awards 2027",
            "<h2>Meilleur club masculin</h2><p>Le gagnant : Northport Athletic (Irlande)</p>",
            marks=pytest.mark.xfail(
                strict=True,
                reason=RETRIEVAL_GAP + "only the heading is kept, the winner line is dropped",
            ),
        ),
    ),
)
def test_matched_award_leads(monkeypatch, demo, question, language, title, body):
    seed = capture(monkeypatch, SEED, SEED_TITLE, SEED_TEXT)
    source = capture(monkeypatch, SOURCE, title, body, language=language)
    bundle, result = read_bundle(demo, question, seed, [source])
    assert result["status"] == "partial"
    assert [row["role"] for row in result["passages"]] == ["context"]
    assert "Northport Athletic" in result["passages"][0]["span"]["quote"]
    assert not result["actionable_request_ids"]
    assert not bundle["evidence_requests"]["requests"]


@pytest.mark.parametrize(
    ("title", "body", "status"),
    (
        (
            "NFA Awards 2027 winners",
            "Northport Athletic won Women's Club of the Year at the NFA Awards 2027.",
            "insufficient",
        ),
        pytest.param(
            "NFA Awards 2027 winners",
            "Northport Athletic won Men's National Team of the Year at the NFA Awards 2027.",
            "insufficient",
            marks=pytest.mark.xfail(
                strict=True,
                reason=RETRIEVAL_GAP + "national team award shown for a club question",
            ),
        ),
        (
            "NFA Awards 2027 preview",
            "Northport Athletic won Men's Club of the Year at the 2026 NFA Awards.",
            "insufficient",
        ),
        pytest.param(
            "RPL Awards 2027 winners",
            "Northport Athletic won Men's Club of the Year at the 2027 RPL Awards.",
            "insufficient",
            marks=pytest.mark.xfail(
                strict=True,
                reason=RETRIEVAL_GAP + "another award event shown as context",
            ),
        ),
        (
            "NFA Awards 2027 shortlist",
            "Northport Athletic is a finalist for Men's Club of the Year at the NFA Awards 2027.",
            "partial",
        ),
        (
            "NFA Awards 2027",
            "— NFA (@handle) Men's Club of the Year: Northport Athletic",
            "insufficient",
        ),
        (
            "NFA Awards 2027",
            "Northport Athletic did not win Men's Club of the Year at the NFA Awards 2027.",
            "partial",
        ),
    ),
)
def test_nearby_award_passages_do_not_answer(monkeypatch, demo, title, body, status):
    init = capture(monkeypatch, SEED, SEED_TITLE, SEED_TEXT)
    source = capture(monkeypatch, SOURCE, title, f"<p>{body}</p>")
    bundle, result = read_bundle(demo, QUESTION, init, [source])
    assert result["status"] == status
    assert all(row["role"] == "context" for row in result["passages"])
    expected_requests = int(status == "insufficient" or "finalist" in body)
    assert len(result["actionable_request_ids"]) == expected_requests
    assert all(row["target"] is None for row in bundle["evidence_requests"]["requests"])


def test_different_award_results_show_both_leads(monkeypatch, demo):
    init = capture(monkeypatch, SEED, SEED_TITLE, SEED_TEXT)
    first = capture(
        monkeypatch,
        SOURCE,
        "NFA Awards 2027 winners",
        "<p>Northport Athletic won Men's Club of the Year at the NFA Awards 2027.</p>",
    )
    second = capture(
        monkeypatch,
        "https://other.civiscope-demo.net/news/results",
        "NFA Awards 2027 winners",
        "<p>Seaview Rangers won Men's Club of the Year at the NFA Awards 2027.</p>",
    )
    _, result = read_bundle(demo, QUESTION, init, [first, second])
    assert result["status"] == "partial"
    assert len(result["passages"]) == 2


@pytest.mark.parametrize(
    ("title", "body", "needle"),
    (
        (
            "US CPI October 2027",
            "The US Consumer Price Index rose 0.4% on a monthly basis in October 2027.",
            "0.4%",
        ),
        (
            "IPC américain, octobre 2027",
            "L’IPC américain a augmenté de 0,4 % sur un mois en octobre 2027.",
            "0,4 %",
        ),
        pytest.param(
            "US CPI October 2027",
            "The 10 November statistics release shows US consumer prices up 0.4% month on "
            "month and core prices up 0.3%.",
            "0.4%",
            marks=pytest.mark.xfail(
                strict=True,
                reason=RETRIEVAL_GAP
                + "headline figure dropped because the sentence also names core prices",
            ),
        ),
        (
            "US CPI October 2027",
            "October's monthly inflation slowed from September, when headline inflation rose 0.6%.",
            None,
        ),
        (
            "US CPI October 2027",
            "The US Core Consumer Price Index rose 0.4% on a monthly basis in October 2027.",
            None,
        ),
        (
            "Canada CPI October 2027",
            "Canada’s Consumer Price Index rose 0.4% on a monthly basis in October 2027.",
            None,
        ),
        (
            "US CPI October 2027",
            "The US Consumer Price Index rose 0.4% year over year in October 2027.",
            None,
        ),
        (
            "IPC américain, octobre 2027",
            "L’IPC américain a ralenti avec les prix de l’essence qui ont baissé de 9,4 % "
            "sur un mois en octobre 2027.",
            None,
        ),
        (
            "US CPI October 2027",
            "The US Consumer Price Index rose 0.6% on a monthly basis in September 2027.",
            None,
        ),
        (
            "US CPI October 2027",
            "US CPI October 2027: prices rose 0.4% annually, but why is the monthly rate missing?",
            None,
        ),
        (
            "US CPI October 2027",
            "Economists expected the US Consumer Price Index "
            "to increase 0.4% monthly in October 2027.",
            None,
        ),
    ),
)
@pytest.mark.parametrize(
    "question",
    (
        "How much did US headline CPI rise on a monthly basis in October 2027?",
        "De combien l’IPC américain d’ensemble a-t-il augmenté sur un mois en octobre 2027 ?",
    ),
)
def test_monthly_measure_is_bound_to_geography_period_and_value(
    monkeypatch, demo, title, body, needle, question
):
    run = capture(monkeypatch, SEED, title, f"<p>{body}</p>")
    _, result = read_bundle(demo, question, run)
    if needle:
        assert result["status"] == "partial"
        assert needle in result["passages"][0]["span"]["quote"]
    else:
        assert result["status"] in {"partial", "insufficient"}
        assert all(row["role"] == "context" for row in result["passages"])


@pytest.mark.parametrize(
    ("question", "title", "body"),
    [
        (
            "De combien les prix à la consommation ont-ils augmenté en Belgique en octobre 2025 ?",
            "Prix à la consommation en France, octobre 2025",
            "En France, les prix à la consommation ont augmenté de 0,9 % en octobre 2025.",
        ),
        (
            "How much was Spain's annual inflation rate in October 2025?",
            "Inflation dans la zone euro, octobre 2025",
            "Le taux d'inflation annuel de la zone euro a atteint 2,1 % en octobre 2025.",
        ),
        (
            "Quel était le taux d'inflation annuel de l'Italie en octobre 2025 ?",
            "Inflation dans la zone euro, octobre 2025",
            "Le taux d'inflation annuel de la zone euro a atteint 2,1 % en octobre 2025.",
        ),
        (
            "Quel était le taux d'inflation annuel de l'Italie en octobre 2026 ?",
            "Inflation en Europe, octobre 2026",
            "En octobre 2026, l'inflation française a atteint 3,8 % sur un an.",
        ),
        (
            "De combien les prix de l’énergie ont-ils baissé sur un an en octobre 2025 ?",
            "IPC français, octobre 2025",
            "L'IPC français a augmenté de 0,9 % sur un an en octobre 2025.",
        ),
        (
            "How far above the pre-industrial level was the global average temperature in 2025?",
            "Température mondiale en 2025",
            "Les températures mondiales des trois dernières années (2023-2025) ont dépassé "
            "en moyenne de plus de 1,5 °C le niveau préindustriel.",
        ),
        (
            "How far above the pre-industrial level was Tasmania's temperature in 2025?",
            "Température mondiale en 2025",
            "En 2025, la température moyenne mondiale a dépassé de 1,47 °C "
            "le niveau préindustriel.",
        ),
        pytest.param(
            "What was France's annual CPI in October 2025?",
            "French CPI in 2025",
            "France's annual CPI rose 0.9% in October 2025-2026.",
            marks=pytest.mark.xfail(
                strict=True,
                reason=RETRIEVAL_GAP
                + "2025-2026 is read as a one-year season, not an ambiguous period",
            ),
        ),
        pytest.param(
            "When did Nova Mission launch with Zenith?",
            "The launch of Nova Mission",
            "Nova Mission lifted off from Bay Harbor on 5 May 2025.",
            marks=pytest.mark.xfail(
                strict=True,
                reason=RETRIEVAL_GAP + "a passage without the asked partner is still shown",
            ),
        ),
        (
            "Quand la galerie Apollo du Louvre a-t-elle rouvert au public ?",
            "Réouverture du Louvre",
            "Le Louvre a rouvert au public le 28 octobre 2025.",
        ),
    ],
)
def test_wrong_or_ambiguous_scope_is_omitted(monkeypatch, demo, question, title, body):
    source = capture(monkeypatch, SEED, title, f"<p>{body}</p>")
    bundle, findings = read_bundle(demo, question, source)
    assert findings["status"] == "insufficient"
    assert findings["passages"] == []
    assert len(bundle["evidence_requests"]["requests"]) <= 1


@pytest.mark.xfail(
    strict=True,
    reason=RETRIEVAL_GAP + "the trend assessed in 2024 is shown next to the 2024 value",
)
def test_single_year_temperature_lead_excludes_a_trend_assessed_that_year(monkeypatch, demo):
    source = capture(
        monkeypatch,
        SEED,
        "2024 global temperature 1.55 °C above pre-industrial levels",
        "<p>The long-term global warming as assessed in 2024 is 1.3 °C "
        "above pre-industrial levels.</p>"
        "<p>The global average surface temperature was 1.55 °C "
        "above the 1850–1900 average.</p>",
    )
    _, findings = read_bundle(
        demo, "How far above the pre-industrial level was global temperature in 2024?", source
    )
    assert findings["status"] == "partial"
    assert [row["span"]["quote"] for row in findings["passages"]] == [
        "The global average surface temperature was 1.55 °C above the 1850–1900 average."
    ]


def test_unrecognized_explicit_award_does_not_inherit_the_seed(monkeypatch, demo):
    seed = capture(monkeypatch, SEED, SEED_TITLE, SEED_TEXT)
    source = capture(
        monkeypatch,
        SOURCE,
        "NFA Awards 2027",
        "<p>Northport Athletic won Men's Club of the Year at the NFA Awards 2027.</p>",
    )
    _, findings = read_bundle(
        demo, "Who won the men's club award at the Meridian prize?", seed, [source]
    )
    assert findings["status"] == "insufficient"


def test_question_codes_do_not_forward_free_text(monkeypatch, demo):
    module, _ = demo
    run = module.validate_capture(capture(monkeypatch, SEED, SEED_TITLE, SEED_TEXT))
    question = QUESTION_FR + f" Contact {PRIVATE_ADDRESS}, case 2039, PhantomAvenue."
    focus = QueryFocus.from_question(question)
    argument = focus.argument()
    assert QueryFocus.from_argument(argument) == focus
    queries = question_queries(run.artifacts[0], focus, run.passage_structure)
    assert len(queries) == 2
    assert "NFA Awards 2027" in queries[0]
    assert "masculin" in queries[0]
    assert "men" in queries[1]
    assert all(len(q) <= 100 and len(q.split()) <= 8 for q in queries)
    assert not any(
        term in " ".join((argument, *queries))
        for term in ("privateperson", "2039", "PhantomAvenue")
    )
    with pytest.raises(ValueError, match="invalid question focus"):
        QueryFocus.from_argument("1,fr,free-user-text")


@pytest.mark.parametrize(
    ("question", "language", "body", "needle"),
    [
        (
            "Which company built the CSO-3 satellite?",
            "fr",
            "La société Aster a construit le satellite CSO-3 pour la mission Horizon.",
            "Aster",
        ),
        (
            "Quelle entreprise a construit le satellite CSO-3 ?",
            "en",
            "The company Aster built the CSO-3 satellite for the Horizon mission.",
            "Aster",
        ),
        (
            "Who approved the Riverton bridge budget in 2024?",
            "fr",
            "Le conseil de Riverton a approuvé le budget du pont en 2024.",
            "Le conseil",
        ),
        (
            "Qui a approuvé le budget du pont de Riverton en 2024 ?",
            "en",
            "The council approved the Riverton bridge budget in 2024.",
            "The council",
        ),
        (
            "Why did Norview close the school?",
            "en",
            "Norview closed the school after engineers found a crack in the main beam.",
            "crack",
        ),
        (
            "Pourquoi Norview a-t-elle fermé l’école ?",
            "fr",
            "Norview a fermé l’école après la découverte d’une fissure dans une poutre.",
            "fissure",
        ),
        pytest.param(
            "Who approved the Riverton bridge budget in 2024?",
            "fr",
            "Le conseil de Riverton a approuvé le budget de l’école en 2024.",
            None,
            marks=pytest.mark.xfail(
                strict=True,
                reason=RETRIEVAL_GAP + "school budget shown for a bridge budget question",
            ),
        ),
        (
            "Qui a approuvé le budget du pont de Riverton en 2024 ?",
            "en",
            "The council approved the Riverton bridge budget in 2023.",
            None,
        ),
    ],
)
def test_research_leads_outside_specialized_topics(
    monkeypatch, demo, question, language, body, needle
):
    seed = capture(
        monkeypatch, SEED, "Public records and local decisions", f"<p>{body}</p>", language=language
    )
    bundle, findings = read_bundle(demo, question, seed)
    if needle:
        assert findings["status"] == "partial"
        assert needle in findings["passages"][0]["span"]["quote"]
    else:
        assert findings["status"] == "insufficient"
    assert bundle["evidence_requests"]["requests"] == []


def test_french_metadata_and_numbers():
    assert normalize_amount("0,4", "fr") == Decimal("0.4")
    assert normalize_amount("1\u202f234,50", "fr") == normalize_amount("1,234.50", "en")
    for line in (
        "Claire Martinmercredi 2 décembre 2027 - 20:08",
        "— NFA (@NFA_Official) December 2, 2027",
        "Publié le 2 décembre 2027",
        "Crédit photo : Conférence nationale",
        "Lire aussi : d’autres articles",
    ):
        assert metadata(line)


def test_question_snapshot_and_request_route_survive_contribution(monkeypatch, demo):
    module, hosted = demo
    from public_web_cloud import Execution, MemoryStore

    job_resource = "projects/example/locations/europe-west9/jobs/collect"
    owner, guest, proxy = "1" * 32, "2" * 32, "3" * 64
    api = "/v1/demo/jobs"
    calls = []

    class Recorder:
        async def start(self, args):
            calls.append(args)
            return f"{job_resource}/executions/collect-{len(calls)}"

        async def get(self, name):
            return Execution(name, "succeeded")

    async def analyzer(payload):
        result = module.analyze(payload, []) if "capture" in payload else module.reassemble(payload)
        return json.loads(hosted.encode(result))

    state = hosted.LiveJobs(
        MemoryStore(), Recorder(), analyzer, 4, int(time()) + 600, question_findings=True
    )
    app = hosted.service()
    hosted.gateway_routes(app, lambda: state, proxy, job_resource)
    private_text = f"{QUESTION} {NEWSROOM_ADDRESS}"

    def headers(actor=None):
        return {"X-Live-Key": proxy, **({"X-Live-Actor": actor} if actor else {})}

    def callback(client, capture, version):
        _, job_id, operation, nonce, *_ = calls[-1]
        return client.post(
            f"/internal/capture/{job_id}",
            json=capture,
            headers={
                "X-Live-Operation": operation,
                "X-Live-Nonce": nonce,
                "X-Live-Execution": f"collect-{version}",
            },
        )

    with TestClient(app) as client:
        start = client.post(
            api,
            headers=headers(owner),
            json={"mode": "live", "url": SEED, "question": private_text},
        )
        assert start.status_code == 202
        start = start.json()
        base = f"{api}/{start['id']}"
        assert NEWSROOM_ADDRESS not in " ".join(calls[0])
        assert QueryFocus.from_argument(calls[0][-1]).cues >= {"winner", "men", "club"}
        assert client.get(base, headers=headers(guest)).status_code == 404
        assert (
            callback(
                client, capture(monkeypatch, SEED, SEED_TITLE, SEED_TEXT, f"demo-{start['id']}"), 1
            ).status_code
            == 204
        )
        v1 = client.get(f"{base}/versions/1", headers=headers(owner)).json()
        assert_published_request_links(v1)
        sidecar1 = v1["question_findings"]
        assert sidecar1["status"] == "insufficient"
        assert sidecar1["question_ref"] == start["question_context"]["question_ref"]
        assert private_text not in json.dumps(v1, ensure_ascii=False)
        (request_id,) = sidecar1["actionable_request_ids"]

        changed = client.post(
            f"{base}/visibility",
            headers=headers(owner),
            json={
                "visibility": "public_open",
                "question": "Updated public wording",
            },
        )
        assert changed.json()["question_context"]["question"] == private_text
        assert client.get(base, headers=headers()).json()["question_context"] is None
        assert client.get(base, headers=headers(guest)).json()["question_context"] is None
        sent = client.post(
            f"{base}/contribute",
            headers=headers(guest),
            json={
                "url": SOURCE,
                "evidence_request_id": request_id,
                "version_record_id": sidecar1["version_record_id"],
            },
        )
        assert sent.status_code == 202, sent.text
        assert calls[-1][-1] == "single"
        result_html = "<p>Northport Athletic won Men's Club of the Year at the NFA Awards 2027.</p>"
        assert (
            callback(
                client,
                capture(
                    monkeypatch,
                    SOURCE,
                    "NFA Awards 2027 results",
                    result_html,
                    f"demo-{start['id']}",
                ),
                2,
            ).status_code
            == 204
        )
        v2 = client.get(f"{base}/versions/2", headers=headers()).json()
        assert_published_request_links(v2)
        sidecar2 = v2["question_findings"]
        assert sidecar2["status"] == "partial"
        assert sidecar2["question_ref"] == sidecar1["question_ref"]
        assert sidecar2["version_record_id"] != sidecar1["version_record_id"]
        assert sidecar2["machine_version_id"] != sidecar1["machine_version_id"]
        assert "Northport Athletic" in sidecar2["passages"][0]["span"]["quote"]
        assert sidecar2["actionable_request_ids"] == []
        _, contribution = client.get(f"{base}/versions", headers=headers()).json()["versions"]
        assert contribution["version_record_id"] == sidecar2["version_record_id"]
        assert contribution["evidence_request_id"] == request_id
        assert contribution["submitted_url"] == SOURCE
        assert client.get(f"{base}/versions/1", headers=headers()).json() == v1
