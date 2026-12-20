"""The set on disk, for people to look at: the evaluation draws its documents itself.
`labels.jsonl` is in git; the files are made from code, so they are not."""

import json
from pathlib import Path

from evals.cases import all_cases
from evals.render import render

HERE = Path(__file__).resolve().parent
LABELS = HERE / "labels.jsonl"
FILES = HERE / "dataset" / "synthetic"


def labels_text() -> str:
    return "".join(json.dumps(case.label(), ensure_ascii=False) + "\n" for case in all_cases())


def write(files: Path = FILES, labels: Path = LABELS) -> int:
    """How many files it made."""
    files.mkdir(parents=True, exist_ok=True)
    cases = all_cases()
    for case in cases:
        (files / case.file).write_bytes(render(case))
    labels.write_text(labels_text(), encoding="utf-8")
    return len(cases)
