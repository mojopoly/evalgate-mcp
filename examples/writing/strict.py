"""A plausible bad change: a stricter prompt that also flags numbers. MAE barely moves, but it
flags the protected spans, so the gate fails. Use it to watch compare_runs call a regression."""

import re

from evalgate_mcp import Scored
from examples.writing.stub import TELLS

NUMBERS = r"from \$?[\d.]+k? to \$?[\d.]+k?(?: a month)?|\d+ lines?"


class StrictScorer:
    def score(self, text: str) -> Scored:
        spans = [m.group(0) for p in TELLS if (m := re.search(p, text, flags=re.IGNORECASE))]
        spans += re.findall(NUMBERS, text)
        return Scored(score=max(1, 7 - len(spans)), flagged_spans=spans, cost_usd=0.004)
