"""Offline scorer: counts stock machine phrasing. Free and deterministic, for harness tests."""

import re

from evalgate_mcp import Scored

TELLS = [
    r"in today's fast[- ]paced world",
    r"\bdelve\b",
    r"\bgame[- ]changer\b",
    r"\bunlock\b",
    r"\bleverage\b",
    r"it's not just .{1,40}, it's",
    r"\blet that sink in\b",
    r"\bhere's the thing\b",
    r"\btapestry\b",
    r"\bseamless(ly)?\b",
]


class KeywordScorer:
    """7 reads human, 1 reads machine written. Each distinct tell costs one point."""

    def score(self, text: str) -> Scored:
        spans: list[str] = []
        for pattern in TELLS:
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if match:
                spans.append(match.group(0))
        return Scored(score=max(1, 7 - len(spans)), flagged_spans=spans, cost_usd=0.0)
