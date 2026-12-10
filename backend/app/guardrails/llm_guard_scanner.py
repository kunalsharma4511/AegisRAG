"""LLM Guard (Protect AI) input scanning: prompt injection / jailbreak, plus optional banned topics.

Blocking CPU (transformer classifier): call via run_blocking. Models download on first use.
The topic/scope decision ("is this about the company?") is made by the router node; BanTopics here
is an optional hard deny-list (BANNED_TOPICS), disabled by default because its zero-shot model is
large.
"""
import threading
from dataclasses import dataclass, field

from app.core.config import settings


@dataclass
class GuardVerdict:
    allowed: bool
    reason: str | None = None
    scores: dict = field(default_factory=dict)


class InputGuard:
    def __init__(self) -> None:
        self._scanners: list[tuple[str, object]] | None = None
        self._lock = threading.Lock()

    def warm(self) -> None:
        self._load()

    def _load(self) -> None:
        with self._lock:
            if self._scanners is not None:
                return
            from llm_guard.input_scanners import PromptInjection
            from llm_guard.input_scanners.prompt_injection import MatchType

            scanners: list[tuple[str, object]] = [
                ("prompt_injection",
                 PromptInjection(threshold=settings.prompt_injection_threshold, match_type=MatchType.FULL))
            ]
            if settings.banned_topic_list:
                from llm_guard.input_scanners import BanTopics
                scanners.append(("banned_topic", BanTopics(topics=settings.banned_topic_list, threshold=0.75)))
            self._scanners = scanners

    def scan(self, text: str) -> GuardVerdict:
        self._load()
        scores: dict = {}
        for name, scanner in self._scanners:
            _, valid, risk = scanner.scan(text)
            scores[name] = risk
            if not valid:
                return GuardVerdict(False, name, scores)
        return GuardVerdict(True, None, scores)
