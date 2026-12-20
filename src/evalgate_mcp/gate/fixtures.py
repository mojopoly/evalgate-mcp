"""Fixtures: one JSON file per case, carrying a hand label or an expected range, never both."""

import json
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Fixture(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    label: int | None = None
    expected_range: tuple[int, int] | None = None
    never_flag_spans: list[str] = Field(default_factory=list)
    notes: str | None = None

    @model_validator(mode="after")
    def label_xor_range(self) -> Self:
        if (self.label is None) == (self.expected_range is None):
            raise ValueError(f"{self.id}: set exactly one of label or expected_range")
        if self.expected_range is not None:
            lo, hi = self.expected_range
            if lo > hi:
                raise ValueError(f"{self.id}: expected_range low is above high")
        for span in self.never_flag_spans:
            if span not in self.text:
                raise ValueError(f"{self.id}: never_flag span not in text: {span[:60]!r}")
        return self


def load_fixtures(directory: Path) -> list[Fixture]:
    fixtures = [
        Fixture.model_validate(json.loads(path.read_text(encoding="utf-8")))
        for path in sorted(directory.glob("*.json"))
        if not path.name.startswith("_")
    ]
    if not fixtures:
        raise ValueError(f"no fixtures in {directory}")
    ids = [f.id for f in fixtures]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise ValueError(f"duplicate fixture ids: {dupes}")
    return fixtures
