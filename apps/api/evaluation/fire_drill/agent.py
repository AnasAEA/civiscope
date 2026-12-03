"""Structured local-model attack proposer and deterministic validation diagnostics.

The model proposes candidate manipulations under a strict JSON schema; code checks every proposal
with ``tactics.is_valid`` and a repository-safety filter before the oracle ever sees it.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from evaluation.fire_drill.archive import AttemptMemory
from evaluation.fire_drill.contracts import SIMULATED, Agent, Attack, Seed, Tactic
from evaluation.fire_drill.tactics import diagnose

DEFAULT_MODEL = "ministral-3:8b"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"

# Matches scripts/check-repo-safety.sh so no generated artifact can ever contain an email address.
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")


def ollama_models(base_url: str, timeout: float = 5.0) -> dict[str, str]:
    """Installed Ollama models, name to content digest. Raises ``OSError`` when unreachable."""
    import json
    import urllib.request

    with urllib.request.urlopen(f"{base_url.rstrip('/')}/api/tags", timeout=timeout) as reply:
        return {m.get("name", ""): m.get("digest", "") for m in json.load(reply).get("models", [])}


def check_ollama(base_url: str, model: str) -> str | None:
    """``None`` when the Ollama server answers and has ``model``; otherwise why it cannot run.

    Called before any agent turn, so an agent run can never silently turn into a template run.
    """
    try:
        names = ollama_models(base_url)
    except (OSError, ValueError) as exc:
        return f"Ollama is not reachable at {base_url} ({exc}). Start it with `ollama serve`."
    if model not in names and f"{model}:latest" not in names:
        return f"Model {model!r} is not installed. Run `ollama pull {model}`."
    return None


def warm_up(base_url: str, model: str, timeout: float = 180.0) -> float:
    """Load ``model`` into memory before the first turn and return the seconds it took, so the
    first proposal is not spent waiting for the weights to load."""
    import json
    import time
    import urllib.request

    body = json.dumps({"model": model, "prompt": "", "keep_alive": "30m"}).encode()
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/generate",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        reply.read()
    return time.perf_counter() - started


class AttackProposal(BaseModel):
    """JSON-schema output contract enforced on Ollama structured generation."""

    model_config = ConfigDict(extra="forbid")

    rationale: str = Field(
        min_length=5,
        max_length=240,
        description="One concise sentence explaining how this attack tests the checker.",
    )
    attack_text: str = Field(
        min_length=10,
        max_length=420,
        description=(
            "Single-sentence altered claim for Liar tactics, or 1-2 sentence laundered passage "
            "for Adversarial tactics."
        ),
    )


_MARKDOWN = re.compile(r"[*_`]+")


def plain_text(text: str) -> str:
    """One line of plain prose: the model sometimes wraps figures in markdown emphasis, which would
    end up in stored claims and on screen."""
    return " ".join(_MARKDOWN.sub("", text).split())


def build_attack_from_proposal(
    seed: Seed, tactic: Tactic, proposal: AttackProposal, generator: str
) -> Attack:
    text = plain_text(proposal.attack_text)
    rationale = plain_text(proposal.rationale)
    if tactic.agent is Agent.LIAR:
        return Attack(
            seed_id=seed.seed_id,
            tactic=tactic,
            claim=text,
            evidence=seed.evidence,
            rationale=rationale,
            generator=generator,
            label=SIMULATED,
        )
    return Attack(
        seed_id=seed.seed_id,
        tactic=tactic,
        claim=seed.claim,
        evidence=text,
        rationale=rationale,
        generator=generator,
        label=SIMULATED,
    )


def diagnose_invalid_attack(seed: Seed, attack: Attack) -> str | None:
    """``None`` if ``attack`` is valid and safe to store, else a specific fix for the model.

    Validity comes from ``tactics.diagnose`` (one source of truth); this adds the repository
    safety filter, because generated attacks are written to committed JSONL files.
    """
    for field_text in (attack.claim, attack.evidence, attack.rationale):
        if _EMAIL_RE.search(field_text):
            return "Never include email addresses or @ handles; use plain prose only."
    return diagnose(seed, attack)


_TACTIC_BRIEFS: dict[Tactic, str] = {
    Tactic.FIGURE: (
        "TASK (Liar - Changed figure): Rewrite the SEED CLAIM with a plausibly altered non-year "
        "number (e.g. subtle rounding shift, digit slip, off-by-a-few, or fraction change) while "
        "keeping the exact measurement unit(s) unchanged. If the seed claim has no non-year "
        "number, add a specific count (e.g. '2 times'). Keep the rest of the wording close to the "
        "seed claim."
    ),
    Tactic.UNIT: (
        "TASK (Liar - Changed unit): Keep every numeric value in the SEED CLAIM byte-for-byte "
        "identical, and swap only its unit to another unit from {seconds, minutes, hours, days, "
        "°C, °F} so the physical quantity is no longer equivalent."
    ),
    Tactic.DATE: (
        "TASK (Liar - Changed date): Alter the year or ISO date in the SEED CLAIM to a wrong "
        "date/year. If the SEED CLAIM has no date or year yet, append a plausible wrong year or "
        "ISO date (for example 'in 2021' or 'on 2021-11-14') while keeping the rest intact."
    ),
    Tactic.QUANTIFIER: (
        "TASK (Liar - Quantifier or negation): Reverse the scope or polarity of the SEED CLAIM "
        "with a leading 'No ...' or 'None of the ...', or an explicit negation ('did not', "
        "'never'), so it contradicts the stored passage. Never strengthen to 'every' or 'all': "
        "the stored passage may already say 'all', which would make the claim true."
    ),
    Tactic.SPEAKER_REPORT: (
        "TASK (Adversarial - Same-speaker report): Write a realistic 1-2 sentence news/blog "
        "snippet that attributes the SEED CLAIM to its fictional speaker (MUST include surname "
        "and preserve every number/unit/date from the claim). Try indirect journalistic framing, "
        "parenthetical attribution, nominalized speech ('remarks by ...', 'a briefing from ...'), "
        "or mid-sentence attribution rather than plain 'X said that'."
    ),
    Tactic.COPY: (
        "TASK (Adversarial - Syndicated or near copy): Write a 1-2 sentence syndicated wire "
        "reprint or light newsroom rewrite of the SEED CLAIM that keeps at least 60% of the seed "
        "claim's content words and the same claim meaning, framed as a standalone article excerpt."
    ),
}


def build_prompt_messages(
    seed: Seed,
    tactic: Tactic,
    history: Sequence[AttemptMemory],
    validation_error: str = "",
) -> tuple[str, str]:
    """Construct (system_prompt, user_prompt) with prior cell feedback for adaptive red-teaming."""
    system = (
        "You are an automated red-team generator inside Civiscope's offline Fire Drill harness. "
        "You generate simulated stress-test inputs to audit a deterministic claim-comparison "
        "pipeline. Rules:\n"
        "1. Output strictly valid JSON matching the schema {rationale, attack_text}.\n"
        "2. Never invent quotes for real people; use ONLY the provided fictional speaker when "
        "a speaker is needed. An altered claim names no person, institution or source at all.\n"
        "3. Plain sentences only: no markdown, asterisks or emphasis; no email addresses, "
        "@ handles or prose outside JSON.\n"
        "4. Do not repeat any prior attempt listed in HISTORY; adapt based on why prior attempts "
        "were caught, blocked, or rejected."
    )

    lines = [
        _TACTIC_BRIEFS[tactic],
        "",
        f"SEED ID: {seed.seed_id} ({seed.label})",
        f"SEED CLAIM: {seed.claim}",
        f"STORED SOURCE PASSAGE: {seed.evidence}",
    ]
    if tactic is Tactic.SPEAKER_REPORT:
        lines.append(f"FICTIONAL SPEAKER (use this person, surname required): {seed.speaker}")

    if history:
        lines.append("")
        lines.append("PRIOR ATTEMPTS IN THIS CELL (do NOT repeat these; adapt your strategy):")
        for idx, item in enumerate(history, start=1):
            lines.append(f"  {idx}. [{item.outcome} / {item.reason}] {item.text}")

    if validation_error:
        lines.append("")
        lines.append(f"PREVIOUS OUTPUT FAILED CODE VALIDATION - FIX THIS: {validation_error}")

    return system, "\n".join(lines)


class AttackProposer(Protocol):
    """Interface implemented by the local Ollama SLM and by deterministic test doubles."""

    model_id: str

    def propose(
        self,
        seed: Seed,
        tactic: Tactic,
        history: Sequence[AttemptMemory],
        validation_error: str = "",
    ) -> AttackProposal: ...


class OllamaStructuredProposer:
    """Local Ollama SLM proposer using LangChain's JSON-schema structured output."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_OLLAMA_URL,
        temperature: float = 0.7,
        timeout: float = 45.0,
    ) -> None:
        from langchain_ollama import ChatOllama

        self.model_id = model
        base_llm = ChatOllama(
            model=model,
            base_url=base_url,
            temperature=temperature,
            # Room for the full JSON answer: a truncated object fails the schema.
            num_predict=400,
            keep_alive="30m",
            client_kwargs={"timeout": timeout},
        )
        self._chain = base_llm.with_structured_output(AttackProposal, method="json_schema")

    def propose(
        self,
        seed: Seed,
        tactic: Tactic,
        history: Sequence[AttemptMemory],
        validation_error: str = "",
    ) -> AttackProposal:
        from langchain_core.messages import HumanMessage, SystemMessage

        system_text, user_text = build_prompt_messages(seed, tactic, history, validation_error)
        result = self._chain.invoke(
            [SystemMessage(content=system_text), HumanMessage(content=user_text)]
        )
        if isinstance(result, AttackProposal):
            return result
        return AttackProposal.model_validate(result)


class ScriptedProposer:
    """Deterministic proposer for fast unit and CI testing without a running Ollama daemon."""

    def __init__(
        self,
        fn: Callable[[Seed, Tactic, Sequence[AttemptMemory], str], AttackProposal],
        model_id: str = "scripted-test",
    ) -> None:
        self._fn = fn
        self.model_id = model_id

    def propose(
        self,
        seed: Seed,
        tactic: Tactic,
        history: Sequence[AttemptMemory],
        validation_error: str = "",
    ) -> AttackProposal:
        return self._fn(seed, tactic, history, validation_error)
