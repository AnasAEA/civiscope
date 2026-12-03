"""Offline claim and evidence-request preview for an existing publication."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import islice
from unicodedata import normalize

from civiscope_api.contracts import (
    ArtifactPassageStructure,
    ArtifactVersion,
    EvidenceSpan,
    InvestigationRunResult,
    MachineInvestigationVersion,
)
from civiscope_api.gaps.claims import (
    _BARE_YEAR,
    _DATE,
    _DATE_LINE,
    _DIRECTIVE,
    _MONTH_DAY,
    _NEEDS_PREVIOUS,
    _NUMBER,
    _QUANTITY,
    _SCOPE_EXCEPTION,
    MAX_CLAIMS,
    MAX_PASSAGES,
    _passages,
    _sentence_ranges,
    _terms,
    claim_key,
)
from civiscope_api.gaps.contracts import (
    ReferenceRole,
    RequestKind,
    request_id_for,
)
from civiscope_api.gaps.demo_reassembly import _anchor_version_id, _norm
from civiscope_api.gaps.rules import _mismatch
from civiscope_api.review.requests import EvidenceRequestsResponse, _references_within_publication

_PROVISION_ID = r"(?:[A-Z]\.\s*)?\d+(?:[.-]\d+)*(?:\s*\([\da-z]+\))*"
_PROVISION = re.compile(
    rf"(?:\b(?:articles?|arts?\.?|sections?)|§{{1,2}})\s*{_PROVISION_ID}"
    rf"(?:\s*(?:,\s*(?:and\s+|et\s+)?|\band\b|\bet\b|&)\s*{_PROVISION_ID})*",
    re.I,
)
_RULE_CUE = re.compile(
    r"\b(?:requires?|prohibits?|provides?|stipulates?|governs?|appl(?:y|ies|icable)|"
    r"prévoit|prévoient|interdit|interdisent|impose|imposent|applicables?|s[’']appliqu\w+)\b",
    re.I,
)
_ATTRIBUTION = re.compile(
    r"\b(?:said|says|argued|claimed|alleged|wrote|stated|announced|asked (?:for|that|the)|"
    r"demand(?:e|ait) que|(?:a|ont) (?:déclaré|indiqué|estimé|affirmé|soutenu|annoncé|écrit)|"
    r"selon|according to)\b",
    re.I,
)
_AUTHORITY = re.compile(
    r"\b(?:board|court|panel|tribunal|council|committee|commission|"
    r"jury|conseil|comit[ée]|cour|arbitral|préfet|préfecture)\b",
    re.I,
)
_DECISION = re.compile(
    r"\b(?:ruled|decided|dismissed|upheld|overturned|reinstated|annulled|granted|revoked|"
    r"rejected|approved|voted|confirm(?:ed|s)|"
    r"(?:rejet|annul|confirm|déclar|décid|homologu|statu|approuv|révoqu|vot)é(?:es?|s)?|"
    r"rétabli(?:es?|s)?)\b",
    re.I,
)
_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_OUTCOME = re.compile(r"\b(?:result|outcome|résultat|score|verdict|appeal|appel|requête)\b", re.I)

# Map a few topic terms across both languages and skip common polarity words and numbers.
_TOPIC_EQUIVALENTS = {
    "win": "outcome",
    "wins": "outcome",
    "winner": "outcome",
    "won": "outcome",
    "result": "outcome",
    "résultat": "outcome",
    "vainqueur": "outcome",
    "gagné": "outcome",
    "remporté": "outcome",
    "decision": "decision",
    "décision": "decision",
    "ruling": "decision",
    "appeal": "appeal",
    "appel": "appeal",
    "final": "final",
    "finale": "final",
}
_TOPIC_WORD = re.compile(r"[^\W\d_]{3,}")
_TOPIC_SKIP = {
    "can",
    "who",
    "what",
    "whether",
    "really",
    "actually",
    "true",
    "false",
    "not",
    "never",
    "which",
    "was",
    "did",
    "the",
    "from",
    "with",
    "and",
    "qui",
    "quel",
    "quelle",
    "quoi",
    "vraiment",
    "vrai",
    "faux",
    "pas",
    "jamais",
    "est",
    "pour",
    "des",
    "les",
    "une",
    "dans",
}


@dataclass(frozen=True, slots=True)
class RecordRequest:
    record_type: str
    english: str
    french: str

    def action(self, language: str | None) -> str:
        return self.french if (language or "").lower().split("-", 1)[0] == "fr" else self.english


REQUESTS = {
    "scope": RecordRequest(
        "measurement",
        "Find the original comparison table with the series, period and baseline.",
        "Cherchez le tableau comparatif d’origine avec les séries, la période et la référence.",
    ),
    "quantity": RecordRequest(
        "measurement",
        "Find the original measurement or count and its unit, period and scope.",
        "Cherchez le relevé ou le décompte d’origine avec l’unité, la période et le périmètre.",
    ),
    "date": RecordRequest(
        "event_record",
        "Find the dated event record or notice issued by the organizer.",
        "Cherchez un procès-verbal daté de l’événement ou un avis émis par l’organisateur.",
    ),
    "legal": RecordRequest(
        "regulation",
        "Find the issuer’s official text of the cited provision and the version in force "
        "on the event date.",
        "Cherchez le texte officiel de la disposition citée, dans sa version en vigueur "
        "à la date des faits.",
    ),
    "decision": RecordRequest(
        "decision",
        "Find the issuing body’s decision or award and its case reference and date. "
        "Include any later appeal decision on the same case.",
        "Cherchez la décision ou la sentence de l’instance qui a statué, avec sa date et la "
        "référence du dossier. Ajoutez toute décision rendue ensuite sur recours.",
    ),
    "interpretation": RecordRequest(
        "decision_and_regulation",
        "Find the decision’s reasons on whether the cited provision applies, and the official "
        "regulation in force at the time.",
        "Cherchez les motifs de la décision sur l’application de la disposition citée "
        "et le règlement officiel en vigueur à la date des faits.",
    ),
    "attribution": RecordRequest(
        "original_statement",
        "Find the speaker’s original statement, submission or transcript, with the speaker, "
        "date and surrounding wording.",
        "Cherchez la déclaration, les écritures ou la transcription d’origine, avec leur "
        "auteur, la date et le passage complet.",
    ),
}


@dataclass(frozen=True, slots=True)
class Candidate:
    span: EvidenceSpan
    kind: str


def classify(text: str) -> str | None:
    decision = _DECISION.search(text)
    attribution = _ATTRIBUTION.search(text)
    provision = _PROVISION.search(text)
    if attribution and (decision is None or attribution.start() <= decision.start()):
        return "attribution"
    if decision and (_AUTHORITY.search(text) or _OUTCOME.search(text)):
        return "decision"
    if provision and _RULE_CUE.search(text):
        words = claim_key(text)
        if re.search(r"\b(?:this case|this matter|cette affaire|en l[’']espèce)\b", words):
            return "interpretation"
        return "legal"
    # Mask identifiers on a copy. The citation stays in the original span.
    without_ids = _PROVISION.sub(" ", text)
    without_dates = _ISO_DATE.sub(" ", without_ids)
    without_dates = _BARE_YEAR.sub(" ", _MONTH_DAY.sub(" ", _DATE.sub(" ", without_dates)))
    if _QUANTITY.search(without_dates) or (
        _DIRECTIVE.search(text) and _NUMBER.search(without_dates)
    ):
        return "quantity"
    if _DATE.search(text) or _MONTH_DAY.search(text):
        return "date"
    return None


def candidates(
    seed: ArtifactVersion, structure: Sequence[ArtifactPassageStructure] = ()
) -> tuple[Candidate, ...]:
    seen = set()
    found = []
    for passage in islice(_passages(seed, structure), MAX_PASSAGES):
        previous_start = None
        for start, end in _sentence_ranges(passage.quote):
            raw = passage.quote[start:end]
            text = raw.strip()
            first = start + len(raw) - len(raw.lstrip())
            context_start, previous_start = previous_start, first
            if not 22 <= len(text) <= 320 or len(text.split()) < 5 or _DATE_LINE.match(text):
                continue
            if len(_terms(text)) < 2 or "|" in text or text.rstrip("»”\"')]").endswith(("?", ":")):
                continue
            kind = classify(text)
            if kind is None:
                continue
            scoped = _SCOPE_EXCEPTION.match(text) is not None
            if scoped or _NEEDS_PREVIOUS.match(text):
                if context_start is None or end - context_start > 320:
                    continue
                text = passage.quote[context_start:end].rstrip()
                first = context_start
            key = claim_key(text)
            if key in seen:
                continue
            seen.add(key)
            offset = passage.start + first
            found.append(
                Candidate(seed.span(offset, offset + len(text)), "scope" if scoped else kind)
            )
    return tuple(sorted(found, key=lambda candidate: candidate.kind != "scope"))


def _topic_terms(text: str) -> set[str]:
    terms = set(_TOPIC_WORD.findall(normalize("NFC", text).casefold())) - _TOPIC_SKIP
    if re.search(r"\b(?:CAN|AFCON)\b", text):
        terms.add("afcon")
    return {_TOPIC_EQUIVALENTS.get(term, term) for term in terms if not _DECISION.fullmatch(term)}


def rank(pool: Sequence[Candidate], focus: str = "") -> tuple[Candidate, ...]:
    """Order a preview by topic overlap. Keep the entire pool and original tie order."""
    terms = _topic_terms(focus[:280])
    return tuple(sorted(pool, key=lambda item: -len(terms & _topic_terms(item.span.quote))))


def preview(
    run: InvestigationRunResult,
    version: MachineInvestigationVersion,
    baseline: EvidenceRequestsResponse,
    *,
    version_record_id: str,
    focus: str = "",
) -> dict:
    parent = version.changes.previous_version_id if version.changes is not None else None
    if (
        baseline.state != "available"
        or baseline.version_record_id != version_record_id
        or baseline.machine_version_id != version.machine_version_id
        or baseline.investigation_id != version.investigation_id
        or version.run_id != run.request.run_id
        or (baseline.comparison and baseline.comparison.previous_machine_version_id != parent)
        or _mismatch(version, run)
        or not _references_within_publication(baseline, version, run)
    ):
        raise ValueError("preview requires the original run, requests and IDs for one publication")
    seed_id = _anchor_version_id(run)
    seed = next((artifact for artifact in run.artifacts if artifact.version_id == seed_id), None)
    if seed is None or seed.version_id not in {ref.version_id for ref in version.artifacts}:
        raise ValueError("preview requires the publication's stored seed artifact")
    pool = rank(candidates(seed, run.passage_structure), focus)
    published = {
        request.request_id: request
        for request in baseline.requests
        if request.kind is RequestKind.CLAIM_PRIMARY_EVIDENCE
    }
    rows = []
    for candidate in pool:
        span = candidate.span
        key = request_id_for(
            version.investigation_id,
            "claim_primary_evidence",
            _norm(run.request.seed_url),
            claim_key(span.quote),
        )
        published_request = published.get(key)
        if published_request:
            (ref,) = (
                ref
                for ref in published_request.references
                if ref.role is ReferenceRole.CLAIM_PASSAGE
            )
            if ref.artifact_version_id != seed.version_id or ref.span is None or ref.quote is None:
                raise ValueError(f"missing published seed citation for {key}")
            span = seed.span(ref.span.start, ref.span.end)
        request = REQUESTS[candidate.kind]
        rows.append(
            {
                "preview_claim_id": f"preview_{key.removeprefix('erq_')}",
                "published_request_id": published_request.request_id if published_request else None,
                "kind": candidate.kind,
                "span": span.model_dump(mode="json"),
                "record_type": request.record_type,
                "action": request.action(seed.language),
            }
        )
    return {
        "format": "claim-request-preview-1",
        "machine_version_id": version.machine_version_id,
        "version_record_id": version_record_id,
        "previous_machine_version_id": parent,
        "leading_count": min(len(rows), MAX_CLAIMS),
        "candidates": rows,
    }
