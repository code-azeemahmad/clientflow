"""Make the evaluation documents (docs/ai-validation.md §6). Everything in them is invented.

    cd apps/api && uv run python scripts/make_synthetic_docs.py

Writes `evals/dataset/synthetic/` (not in git) and `evals/labels.jsonl` (in git).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # `evals` when run as a script

from evals import dataset

if __name__ == "__main__":
    print(f"{dataset.write()} files in {dataset.FILES}")
