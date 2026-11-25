"""Shared evaluation corpus loader, role taxonomy, and holdout quarantine guards."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from civiscope_api.acquisition.extract import extract_html
from civiscope_api.checkpoint_corpus import DATA_DIR, _contained_file, _resolve_file
from civiscope_api.contracts import (
    ArtifactVersion,
    ConnectorKind,
    DiscoveryMethod,
    MethodRef,
    Passage,
    ProvenanceRef,
    SourcePolicyRef,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)
from civiscope_api.retrieval import CandidateLabel, EventFamilyCase, PassageFilterMode

MAX_PASSAGE_CHARS_INVARIANT = 1000
_HTML_EXTRACTION = MethodRef(name="civiscope-html-text", version="1")
_HOLDOUT_FAMILY_TOKEN = "ville_a"

TRAIN_FAMILIES: tuple[str, ...] = (
    "alpes_token",
    "badge_rh",
    "boue_bleue_toxique",
    "ia_education",
    "maxiburger_insectes",
    "montre_pulsex",
    "pluie_oiseaux",
    "satellite_pathogene",
    "tgv_sismique",
)

BENCHMARK_FILTER_MODES: tuple[PassageFilterMode, ...] = (
    "none",
    "structure_aware_pr80",
    "structure_aware_general",
)

ROLE_TO_CANDIDATE_LABEL: Mapping[str, CandidateLabel] = {
    "syndication": CandidateLabel.SYNDICATION,
    "same_language_paraphrase": CandidateLabel.PARAPHRASE,
    "paraphrase": CandidateLabel.PARAPHRASE,
    "multilingual_paraphrase": CandidateLabel.CROSS_LANGUAGE,
    "cross_language": CandidateLabel.CROSS_LANGUAGE,
    "denial": CandidateLabel.DENIAL,
    "quote_only_denial": CandidateLabel.DENIAL,
    "opposing_cause": CandidateLabel.SAME_TOPIC_OTHER_CLAIM,
    "mechanism_or_quantity_dispute": CandidateLabel.SAME_TOPIC_OTHER_CLAIM,
    "temporal_conflict": CandidateLabel.OLD_YEAR_OR_PLACE,
    "multilingual_different_place": CandidateLabel.OLD_YEAR_OR_PLACE,
    "broken_login_wall": CandidateLabel.UNRELATED,
    "unrelated": CandidateLabel.UNRELATED,
}


@dataclass(frozen=True, slots=True)
class LoadedFamily:
    """Loaded event family with extracted artifacts, labels, and fine-grained evidence roles."""

    case: EventFamilyCase
    roles: Mapping[str, str]

    @property
    def family_id(self) -> str:
        return self.case.family_id


def assert_not_holdout(family_id: str, path: Path | str = "") -> None:
    """Block any attempt to load or inspect the quarantined held-out split."""
    if _HOLDOUT_FAMILY_TOKEN in family_id.lower() or _HOLDOUT_FAMILY_TOKEN in str(path).lower():
        raise ValueError(
            f"CustodyViolationError: {_HOLDOUT_FAMILY_TOKEN} is quarantined and cannot be loaded"
        )


def assert_chunk_length_invariant(artifacts: Sequence[ArtifactVersion]) -> int:
    """Verify every extracted passage fits in <= 1,000 chars so BM25 and neural chunks match."""
    max_len = 0
    for artifact in artifacts:
        for passage in artifact.passages:
            length = len(artifact.passage_text(passage).strip())
            if length > max_len:
                max_len = length
            if length > MAX_PASSAGE_CHARS_INVARIANT:
                raise ValueError(
                    f"Passage {artifact.version_id}:{passage.passage_id} has length {length} > "
                    f"{MAX_PASSAGE_CHARS_INVARIANT}, breaking chunk-identity invariant"
                )
    return max_len


def zero_embedding_backend(texts: Sequence[str]) -> np.ndarray:
    """Deterministic zero-vector backend for fast offline tests without neural weights."""
    return np.zeros((len(texts), 8), dtype=np.float32)


def _extract_fixture_artifact(
    *,
    family_id: str,
    family_dir: Path,
    doc: Mapping[str, object],
    policy: SourcePolicyRef,
    collected_at: datetime,
) -> tuple[ArtifactVersion, str]:
    fixture_path = str(doc["fixture_path"])
    html_path = _contained_file(family_dir, _resolve_file(family_dir, fixture_path))
    assert_not_holdout(family_id, html_path)

    body = html_path.read_bytes()
    source_url = str(doc["fictional_source_url"])
    extracted = extract_html(body, base_url=source_url)
    art_id = artifact_id_for(source_url)
    t_digest = text_digest(extracted.text)
    ver_id = artifact_version_id_for(art_id, t_digest, _HTML_EXTRACTION)
    passages = tuple(
        Passage(passage_id=f"p_{idx}", start=start, end=end)
        for idx, (start, end) in enumerate(extracted.passages)
    )
    role = str(doc["intended_evidence_role"])
    discovery = DiscoveryMethod.SEED if role == "seed" else DiscoveryMethod.FEED

    artifact = ArtifactVersion(
        artifact_id=art_id,
        version_id=ver_id,
        source_url=source_url,
        provenance=ProvenanceRef(
            run_id=f"eval-run-{family_id}",
            requested_url=source_url,
            collected_at=collected_at,
            connector=ConnectorKind.FIXTURE,
            source_policy=policy,
            discovery_method=discovery,
        ),
        title=extracted.title,
        language=extracted.language,
        text=extracted.text,
        passages=passages,
        extraction=_HTML_EXTRACTION,
        content_digest=sha256_digest(body),
        text_digest=t_digest,
        declared_published_at=extracted.declared_published_at,
    )
    return artifact, role


def load_family_case(
    family_id: str,
    *,
    data_dir: Path = DATA_DIR,
    allowed_splits: Sequence[str] = ("train",),
) -> LoadedFamily:
    """Load one synthetic event family from disk while enforcing split and holdout guards."""
    assert_not_holdout(family_id, data_dir)

    manifest_path = data_dir / f"dataset_{family_id}.json"
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    split = str(raw.get("split", ""))
    if split == "held-out" or split not in allowed_splits:
        raise ValueError(
            f"Refusing manifest {manifest_path.name} with split={split!r} "
            f"(allowed: {tuple(allowed_splits)})"
        )

    policy = SourcePolicyRef(policy_id=f"eval-{family_id}", version="1")
    collected_at = datetime(2026, 11, 25, 0, 0, tzinfo=UTC)
    family_dir = data_dir / family_id

    seed: ArtifactVersion | None = None
    candidates: list[ArtifactVersion] = []
    labels: dict[str, CandidateLabel] = {}
    roles: dict[str, str] = {}

    for doc in raw["documents"]:
        artifact, role = _extract_fixture_artifact(
            family_id=family_id,
            family_dir=family_dir,
            doc=doc,
            policy=policy,
            collected_at=collected_at,
        )
        if role == "seed":
            seed = artifact
            continue
        if role not in ROLE_TO_CANDIDATE_LABEL:
            raise KeyError(f"Unmapped intended_evidence_role {role!r} in {family_id}")
        candidates.append(artifact)
        labels[artifact.version_id] = ROLE_TO_CANDIDATE_LABEL[role]
        roles[artifact.version_id] = role

    if seed is None:
        raise ValueError(f"Family {family_id!r} has no seed document")

    case = EventFamilyCase(
        family_id=family_id,
        seed=seed,
        candidates=tuple(candidates),
        labels=labels,
    )
    assert_chunk_length_invariant(case.artifacts)
    return LoadedFamily(case=case, roles=roles)


def load_families(
    family_ids: Sequence[str],
    *,
    data_dir: Path = DATA_DIR,
    allowed_splits: Sequence[str] = ("train",),
) -> tuple[LoadedFamily, ...]:
    """Load an ordered sequence of event families from ``data_dir``."""
    return tuple(
        load_family_case(fid, data_dir=data_dir, allowed_splits=allowed_splits)
        for fid in family_ids
    )
