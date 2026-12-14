"""Write the OpenAPI contract to contracts/openapi.json (`make openapi`; CI checks for drift).

The output depends only on the code: the settings variables are cleared and `APP_ENV=test` is
pinned before the app is imported, keys are sorted and the file ends with a newline, so the
same commit always produces the same bytes. `app.openapi()` includes the
`install_problem_openapi` post-processing (problems documented as application/problem+json).

Usage: uv run python scripts/export_openapi.py [--output PATH]
"""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

API_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = API_ROOT.parents[1] / "contracts" / "openapi.json"


def _pin_environment() -> None:
    from app.core.config import Settings  # noqa: PLC0415 - must run before app.main import

    for name in Settings.model_fields:
        os.environ.pop(name.upper(), None)
    os.environ["APP_ENV"] = "test"


def build_schema() -> dict[str, Any]:
    _pin_environment()
    from app.main import create_app  # noqa: PLC0415 - imported after pinning the env

    schema: dict[str, Any] = create_app().openapi()
    return schema


def render(schema: dict[str, Any]) -> str:
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    output: Path = args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(build_schema()), encoding="utf-8")
    sys.stdout.write(f"Wrote {output}\n")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(API_ROOT))
    raise SystemExit(main())
