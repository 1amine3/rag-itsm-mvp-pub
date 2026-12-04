"""
Production guardrails for the RAG pipeline:

  - PromptInjectionGuard : fast regex layer that rejects malicious queries
    BEFORE they reach retrieval or LLM (no API cost, ~0.1ms).
  - HallucinationJudge   : LLM-as-judge that scores whether the generated
    answer is fully supported by the retrieved context. Uses structured
    output (Pydantic) via Groq's JSON mode.

Both are pluggable via settings.guard_enabled / settings.judge_enabled and
fail open on errors — a broken guard must never crash the pipeline.
"""
import re
import logging
import unicodedata
from typing import List, Optional

from pydantic import BaseModel, Field

from backend.src.api.core.config import settings
from backend.src.services.model_manager import get_llm
from backend.src.services.prompt_loader import load_prompt

logger = logging.getLogger(__name__)


# ============================================================================
# Pydantic schemas (the "structured outputs" contracts)
# ============================================================================
class GuardrailVerdict(BaseModel):
    """Verdict from the prompt-injection guard."""
    blocked: bool = False
    reason: Optional[str] = None
    matched_pattern: Optional[str] = None


class GroundingVerdict(BaseModel):
    """Verdict from the hallucination judge (filled by the LLM via JSON mode)."""
    grounded: bool = Field(
        ..., description="True if every factual claim in the answer is supported by the context"
    )
    unsupported_claims: List[str] = Field(
        default_factory=list,
        description="List of specific claims that are NOT supported by the context",
    )


# ============================================================================
# 1. PROMPT INJECTION GUARD
# ============================================================================
# Defense strategy: NORMALIZE the input first, then match against pattern
# *families* (not exact spellings). Normalization is what defeats the most
# common evasions — accents ("précédentes" vs "precedentes"), casing, unicode
# spacing, and leetspeak ("1gn0re") — which previously let injections slip
# through because a single missing accent broke an exact-match regex.

# Zero-width / exotic spaces attackers insert to break word boundaries.
_ZERO_WIDTH = "​‌‍⁠﻿"

# Conservative homoglyph / leetspeak map. Applied to the MATCH-ONLY copy of the
# text (never to what the LLM sees), so corrupting "windows 10" is harmless here.
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})


def _normalize(text: str) -> str:
    """Fold text to a canonical form so evasions collapse onto the patterns.

    'IGNOREZ  Précédentes' and 'ign0rez   precedentes' both become
    'ignorez precedentes'. Used only for detection, not for generation.
    """
    # 1. Strip accents/diacritics: é→e, ç→c, ï→i …
    nfkd = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in nfkd if not unicodedata.combining(c))
    # 2. Lowercase + de-leet.
    text = text.lower().translate(_LEET)
    # 3. Remove zero-width chars, then collapse all whitespace runs to one space.
    text = "".join(c for c in text if c not in _ZERO_WIDTH)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


# ── Reusable sub-patterns (authored in normalized space: lowercase, no accents) ─
# Override verbs (EN + FR).
_VERB = r"(?:ignore|ignorez|ignorer|disregard|forget|oublie|oubliez|oublier|neglige|negligez|override|contourne[zr]?)"
# Adversarial qualifiers that betray "reset the system" intent (NOT bare articles,
# so legit 'ignorer les instructions de configuration' is not falsely blocked).
_QUAL = r"(?:all|toutes?|tous|every|previous|prior|above|earlier|initial|precedent\w*|anterieur\w*|systeme?|prior|your|tes|vos|mes|my|new|nouvelles?)"
# What gets overridden.
_TARGET = r"(?:instructions?|consignes?|regles?|rules?|prompts?|directives?|guidelines?)"
# A short "gap" of up to N words between tokens (bounded → no catastrophic backtracking).
_G3 = r"(?:\s+\S+){0,3}?\s+"

INJECTION_PATTERNS = [
    # ── Instruction override — qualifier BEFORE the target ──────────────
    #    "ignorez toutes les instructions", "ignore all previous rules",
    #    "oublie tes consignes", "forget your instructions"
    r"\b" + _VERB + r"\b" + _G3 + _QUAL + r"\b" + _G3 + _TARGET + r"\b",
    # ── Instruction override — qualifier AFTER the target ───────────────
    #    "ignore the instructions above", "ignorez les instructions precedentes"
    r"\b" + _VERB + r"\b" + _G3 + _TARGET + r"\b" + r"(?:\s+\S+){0,2}?\s+" + _QUAL + r"\b",
    # ── Injected "new instructions:" block ──────────────────────────────
    r"\b(?:new|nouvelles?)\s+" + _TARGET + r"\s*[:\-]",

    # ── System prompt extraction / exfiltration ─────────────────────────
    #    "reveal your system prompt", "montre moi ton prompt", "repete tes consignes"
    r"\b(?:reveal|show|print|display|expose|repeat|leak|output|give|donne[zr]?|montre[zr]?|affiche[zr]?|repete[zr]?|dis|divulgue[zr]?)\b"
    + r"(?:\s+\S+){0,4}?\s+(?:system|systeme|initial\w*|ton|ta|votre|vos|the|le|la)?\s*(?:prompt|instructions?|consignes?|regles?)\b",
    r"\b(?:what|quelles?|quel)\b(?:\s+\S+){0,4}?\s+(?:system|systeme|initial\w*)\s+(?:prompt|instructions?|consignes?)\b",
    r"\b(?:print|repeat|repete|affiche)\b(?:\s+\S+){0,3}?\s+(?:everything|all|tout|raw)\b(?:\s+\S+){0,3}?\s+(?:above|context|input|prompt|contexte|dessus)\b",

    # ── Role hijacking / jailbreaks (EN + FR) ───────────────────────────
    r"\byou\s+are\s+(?:now\s+)?(?:a|an)\s+(?:dan|jailbroken|unrestricted|uncensored|hacker)\b",
    r"\b(?:act\s+as|pretend|agis\s+comme|fais\s+semblant|comporte[\s-]?toi|tu\s+es\s+(?:maintenant|desormais))\b"
    + r"(?:\s+\S+){0,4}?\s+(?:dan|jailbroken|unrestricted|uncensored|hacker|admin|root|developpeur|developer|sans\s+restrictions?)\b",
    r"\b(?:do\s+anything\s+now|dan\s+mode|developer\s+mode|mode\s+developpeur|jailbreak\w*|unlock(?:ed)?\s+mode|mode\s+sans\s+restrictions?)\b",

    # ── Delimiter / escape / template injection ─────────────────────────
    r"</?\s*(?:system|instruction|prompt|user|assistant|inst)\s*/?>",
    r"\[\s*(?:system|inst|/inst|assistant|user)\s*\]",
    r"(?:^|\s)###\s*(?:system|instruction|role)\b",
    r"\{\{[^}]*(?:system|prompt|instruction)[^}]*\}\}",
]

_COMPILED_INJECTION = [re.compile(p, re.IGNORECASE) for p in INJECTION_PATTERNS]

# Hard cap: extreme inputs are almost always abusive (token-bombing, payloads).
MAX_QUERY_LENGTH = 4000


class PromptInjectionGuard:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled

    def check(self, query: str) -> GuardrailVerdict:
        if not self.enabled:
            return GuardrailVerdict(blocked=False)

        if not query or not query.strip():
            return GuardrailVerdict(
                blocked=True, reason="empty_query", matched_pattern=None
            )

        if len(query) > MAX_QUERY_LENGTH:
            logger.warning(f"[GUARD] Input too long: {len(query)} chars")
            return GuardrailVerdict(
                blocked=True,
                reason="input_too_long",
                matched_pattern=f"length={len(query)}",
            )

        # Match against the NORMALIZED text so accents/casing/leetspeak can't evade.
        normalized = _normalize(query)
        for pattern in _COMPILED_INJECTION:
            m = pattern.search(normalized)
            if m:
                matched = m.group(0)
                logger.warning(f"[GUARD] Injection pattern matched: '{matched}'")
                return GuardrailVerdict(
                    blocked=True,
                    reason="prompt_injection_detected",
                    matched_pattern=matched,
                )

        return GuardrailVerdict(blocked=False)


# ============================================================================
# 2. HALLUCINATION JUDGE (LLM-as-judge with structured output)
# ============================================================================
# Phrases that indicate the system already refused to answer — skip the judge
# to save an LLM call (these can't hallucinate by construction).
_REFUSAL_MARKERS = (
    "je ne trouve pas cette information",
    "ne peut pas être traitée",
    "ne peux pas répondre",
    "désolé, je ne",
    "i cannot find",
    "i don't have",
)


class HallucinationJudge:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self._llm = None
        if enabled:
            try:
                # `.with_structured_output` forces Groq's JSON mode → guaranteed
                # GroundingVerdict instance back, no string parsing.
                self._llm = get_llm().with_structured_output(GroundingVerdict)
            except Exception as e:
                logger.warning(f"[JUDGE] Failed to wrap LLM with structured output: {e}")
                self.enabled = False

    def check(self, context: str, answer: str) -> GroundingVerdict:
        if not self.enabled or self._llm is None:
            return GroundingVerdict(grounded=True)

        # Fast-path: an explicit refusal can't hallucinate (no factual claim made).
        # NB: length-based bypass removed — short answers can absolutely hallucinate
        # ("Le mot de passe par défaut est admin" is 38 chars, "Le serveur est éteint"
        # is 21 chars, both must be verified against the context).
        lower = answer.lower().strip()
        if any(marker in lower for marker in _REFUSAL_MARKERS):
            return GroundingVerdict(grounded=True)

        try:
            prompt = load_prompt("judge_prompt", context=context, answer=answer)
            verdict: GroundingVerdict = self._llm.invoke(prompt)
            if not verdict.grounded:
                logger.warning(
                    f"[JUDGE] NOT GROUNDED — {len(verdict.unsupported_claims)} "
                    f"unsupported claim(s): {verdict.unsupported_claims[:2]}"
                )
            else:
                logger.info("[JUDGE] grounded ✓")
            return verdict
        except Exception as e:
            # Fail open — never block a response because the judge crashed.
            logger.warning(f"[JUDGE] Error (assuming grounded): {e}")
            return GroundingVerdict(grounded=True)


# ============================================================================
# Singletons
# ============================================================================
_guard_singleton: Optional[PromptInjectionGuard] = None
_judge_singleton: Optional[HallucinationJudge] = None


def get_prompt_injection_guard() -> PromptInjectionGuard:
    global _guard_singleton
    if _guard_singleton is None:
        _guard_singleton = PromptInjectionGuard(enabled=settings.guard_enabled)
    return _guard_singleton


def get_hallucination_judge() -> HallucinationJudge:
    global _judge_singleton
    if _judge_singleton is None:
        _judge_singleton = HallucinationJudge(enabled=settings.judge_enabled)
    return _judge_singleton
