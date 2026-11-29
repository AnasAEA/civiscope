"""Does a passage support, contradict or say nothing decisive about one claim?

The NLI model reads the evidence (premise) and the claim (hypothesis), in that direction only.
Entailment here means "the page asserts this too", never "this is true". Three rules sit on top
of the model and can only make a verdict weaker:

* a passage that quotes the claim is reporting it, so the quote is masked before the model
  reads the page, and a page that only restates the claim cannot support it;
* an explicit year or date that does not match the reported page stops a support verdict;
* a page that names none of the claim's proper nouns but names others is about something else.
"""

import re
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Literal

import numpy as np

from civiscope_api.retrieval.verifier import XNLI_MODEL_ID, extract_years

Verdict = Literal["support", "contradict", "insufficient"]
NLIBatch = Callable[[Sequence[tuple[str, str]]], np.ndarray]
"""(premise, hypothesis) pairs -> array of shape (n, 3): entailment, neutral, contradiction."""

XNLI_REVISION = "b5113eb38ab63efdd7f280f8c144ea8b13f978ce"
# The production verifier's thresholds, kept as they are: nothing was tuned on our data.
ENTAILMENT_THRESHOLD = 0.5
CONTRADICTION_THRESHOLD = 0.6
CONTEXT_MAX_CHARS = 1200
EARLIER_PUBLICATION_GAP = timedelta(days=7)  # gaps.rules.DATE_CONFLICT_MIN_GAP
MASK = "[…]"

# Only paired quotation marks. Straight quotes cannot tell an opening from a closing one: on a
# copy of the report they matched from the end of one quoted phrase to the start of the next
# and masked the copy's own wording.
_QUOTED = re.compile(r"«\s*([^»\n]{20,}?)\s*»|“([^”\n]{20,}?)”")
_TRIGRAM_MIN = 0.7
_PROPER = re.compile(r"(?<![.!?«\"“]\s)(?<!^)\b([A-ZÀ-Ý][a-zà-ÿ]{2,}(?:[-'][A-ZÀ-Ý]?[a-zà-ÿ]+)*)")
_ACRONYM = re.compile(r"\b([A-Z]{2,}[0-9]*)\b")
_NOT_ENTITIES = frozenset(
    {
        "Les",
        "Le",
        "La",
        "Des",
        "Une",
        "Un",
        "Selon",
        "Dans",
        "Pour",
        "Mais",
        "Cette",
        "Ces",
        "Son",
        "Ses",
        "Leur",
        "Après",
        "Avant",
        "Depuis",
        "Lors",
        "Ainsi",
        "Alors",
        "Aucun",
        "Aucune",
        "Rappel",
        "Mise",
        "Publié",
        "The",
        "This",
        "That",
        "These",
        "Those",
        "According",
        "After",
        "Before",
        "Since",
        "When",
        "While",
        "Its",
        "Their",
        "Our",
        "Officials",
        "Update",
        "Updated",
        "Published",
        "Read",
        "Lire",
        "Voir",
        "Sources",
        "Source",
        "Accueil",
        "Home",
        "Rumeur",
        "Rumour",
        "Note",
    }
)


def _trigrams(text: str) -> set[str]:
    t = re.sub(r"\s+", " ", text.casefold()).strip()
    return {t[i : i + 3] for i in range(len(t) - 2)}


def mask_claim_quotes(context: str, claim: str) -> tuple[str, bool]:
    """Replace quoted restatements of the claim by a mask. Returns (text, whether one was found)."""
    claim_grams = _trigrams(claim)
    found = False

    def replace(match: re.Match) -> str:
        nonlocal found
        quoted = next(g for g in match.groups() if g)
        if len(quoted) > 1.5 * len(claim) + 20:
            return match.group(0)
        grams = _trigrams(quoted)
        if (
            grams
            and claim_grams
            and len(grams & claim_grams) / min(len(grams), len(claim_grams)) >= _TRIGRAM_MIN
        ):
            found = True
            return f"« {MASK} »"
        return match.group(0)

    return _QUOTED.sub(replace, context), found


def bounded_context(passages: Sequence[str], index: int, max_chars: int = CONTEXT_MAX_CHARS) -> str:
    """The matched passage plus the next one (then the previous one) while under ``max_chars``.

    A denial often quotes the claim in one paragraph and refutes it in the next, so the matched
    passage alone reads like support (#47 experiment C: 22/22 quoted denials).
    """
    text = passages[index]
    for neighbour in (index + 1, index - 1):
        if 0 <= neighbour < len(passages):
            joined = (
                f"{text}\n{passages[neighbour]}"
                if neighbour > index
                else f"{passages[neighbour]}\n{text}"
            )
            if len(joined) <= max_chars:
                text = joined
    return text[:max_chars]


def proper_nouns(text: str) -> set[str]:
    names = {m.group(1) for m in _PROPER.finditer(text)} | set(_ACRONYM.findall(text))
    return {n for n in names if n not in _NOT_ENTITIES}


def context_mismatches(
    *,
    claim_texts: Sequence[str],
    seed_text: str,
    seed_published: datetime | None,
    evidence_context: str,
    candidate_text: str,
    candidate_published: datetime | None,
) -> tuple[str, ...]:
    """Reasons the evidence may be about another time or another subject. Empty if none."""
    reasons = []
    if (
        seed_published
        and candidate_published
        and candidate_published < seed_published - EARLIER_PUBLICATION_GAP
    ):
        reasons.append("earlier_publication")
    seed_years = extract_years(" ".join(claim_texts)) or extract_years(seed_text)
    cand_years = extract_years(evidence_context)
    # Only both sides naming years, and none in common. The production check also fires when the
    # report names no year at all, which flags ordinary denials ("le 12 mars 2026 ...").
    if seed_years and cand_years and not (seed_years & cand_years):
        reasons.append("different_year")
    claim_names = proper_nouns(" ".join(claim_texts))
    if claim_names:
        cand_names = proper_nouns(candidate_text)
        if cand_names and not (claim_names & cand_names):
            reasons.append("different_subject")
    return tuple(reasons)


def decide(
    entailment: float,
    contradiction: float,
    *,
    restates_claim_only: bool,
    mismatches: Sequence[str],
) -> Verdict:
    if contradiction >= CONTRADICTION_THRESHOLD and contradiction >= entailment:
        return "contradict"
    if entailment >= ENTAILMENT_THRESHOLD and not restates_claim_only and not mismatches:
        return "support"
    return "insufficient"


def load_nli_batch(
    *,
    local_files_only: bool = True,
    device: str = "cpu",
    batch_size: int = 16,
    max_length: int = 512,
) -> NLIBatch:
    """The pinned mDeBERTa XNLI model as a batched (premise, hypothesis) scorer."""
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(
        XNLI_MODEL_ID, revision=XNLI_REVISION, local_files_only=local_files_only
    )
    model = AutoModelForSequenceClassification.from_pretrained(
        XNLI_MODEL_ID, revision=XNLI_REVISION, local_files_only=local_files_only
    ).to(device)
    model.eval()
    labels = {int(i): name.lower() for i, name in model.config.id2label.items()}
    order = [
        next(i for i, n in labels.items() if "entail" in n),
        next(i for i, n in labels.items() if "neutral" in n),
        next(i for i, n in labels.items() if "contra" in n),
    ]

    def score(pairs: Sequence[tuple[str, str]]) -> np.ndarray:
        if not pairs:
            return np.zeros((0, 3), dtype=np.float32)
        # Sort by length so each batch pads to similar sizes, then put results back in order.
        order_by_len = sorted(range(len(pairs)), key=lambda i: len(pairs[i][0]) + len(pairs[i][1]))
        out = np.zeros((len(pairs), 3), dtype=np.float32)
        with torch.inference_mode():
            for b in range(0, len(order_by_len), batch_size):
                idx = order_by_len[b : b + batch_size]
                enc = tokenizer(
                    [pairs[i][0] for i in idx],
                    [pairs[i][1] for i in idx],
                    padding=True,
                    truncation="only_first",
                    max_length=max_length,
                    return_tensors="pt",
                ).to(device)
                probs = torch.softmax(model(**enc).logits, dim=-1).cpu().numpy()
                out[idx] = probs[:, order]
        return out

    return score
