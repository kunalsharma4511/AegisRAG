"""Microsoft Presidio wrapper.

Ingestion (Phase 3) uses `tag_chunks`: it only RECORDS which PII entity types appear in each chunk
(tag-only, per your decision); stored text is never altered.
Phase 4 reuses `mask` for the input and output guardrail nodes.
Blocking CPU code: call from threads.
"""
import threading
from functools import lru_cache
from typing import Iterable

from app.core.config import settings


# Per-entity minimum scores. Presidio scores a phone number 0.4 on its own and only raises it
# (~0.75) when a cue word such as "phone" or "tel" is nearby, so a global 0.5 threshold misses bare
# numbers in tables or lists. Other entities keep PII_SCORE_THRESHOLD.
ENTITY_MIN_SCORE = {"PHONE_NUMBER": 0.4}


class PresidioService:
    def __init__(self) -> None:
        self._analyzer = None
        self._anonymizer = None
        self._lock = threading.Lock()

    def warm(self) -> None:
        self._load()

    def _load(self) -> None:
        with self._lock:
            if self._analyzer is None:
                from presidio_analyzer import AnalyzerEngine
                from presidio_analyzer.nlp_engine import NlpEngineProvider
                from presidio_anonymizer import AnonymizerEngine

                nlp = NlpEngineProvider(nlp_configuration={
                    "nlp_engine_name": "spacy",
                    "models": [{"lang_code": "en", "model_name": settings.spacy_model}],
                }).create_engine()
                self._analyzer = AnalyzerEngine(nlp_engine=nlp, supported_languages=["en"])
                self._anonymizer = AnonymizerEngine()

                # Presidio's built-in SSN recognizer rejects numbers it considers invalid (for example the
                # famous 078-05-1120, or typos). For masking we want ANY SSN-shaped number hidden.
                from presidio_analyzer import Pattern, PatternRecognizer
                self._analyzer.registry.add_recognizer(PatternRecognizer(
                    supported_entity="US_SSN", name="loose_ssn", supported_language="en",
                    patterns=[Pattern("loose_ssn", r"\b\d{3}-\d{2}-\d{4}\b", 0.6)],
                ))

    def detect(self, text: str, entities: list[str] | None = None):
        self._load()
        floor = min([settings.pii_score_threshold, *ENTITY_MIN_SCORE.values()])
        raw = self._analyzer.analyze(
            text=text, language="en",
            entities=entities or settings.pii_entity_list,
            score_threshold=floor,
        )
        return [r for r in raw
                if r.score >= ENTITY_MIN_SCORE.get(r.entity_type, settings.pii_score_threshold)]

    def entity_types(self, text: str) -> list[str]:
        """Which PII types occur (tag list, includes PERSON). Used for ingestion tagging."""
        return sorted({r.entity_type for r in self.detect(text)})

    def mask(self, text: str) -> tuple[str, list[str]]:
        """Replace PII with <ENTITY_TYPE> placeholders. Returns (masked_text, entity_types)."""
        results = self.detect(text, settings.pii_mask_entity_list)   # structured PII only; names are not masked
        if not results:
            return text, []
        masked = self._anonymizer.anonymize(text=text, analyzer_results=results).text
        return masked, sorted({r.entity_type for r in results})

    def tag_chunks(self, chunks: Iterable) -> list[str]:
        """Set chunk.pii_types on each chunk; return the union for the document registry."""
        union: set[str] = set()
        for c in chunks:
            c.pii_types = self.entity_types(c.text)
            union.update(c.pii_types)
        return sorted(union)


@lru_cache(maxsize=1)
def get_presidio() -> PresidioService:
    return PresidioService()
