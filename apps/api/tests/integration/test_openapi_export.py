"""scripts/export_openapi.py (T1.9): deterministic contract, committed copy up to date."""

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.support import API_ROOT

SCRIPT = API_ROOT / "scripts" / "export_openapi.py"
COMMITTED = API_ROOT.parents[1] / "contracts" / "openapi.json"


def _export(output: Path, **env: str) -> str:
    result = subprocess.run(  # noqa: S603 - fixed interpreter and script path
        [sys.executable, str(SCRIPT), "--output", str(output)],
        cwd=API_ROOT,
        env={"PATH": os.environ.get("PATH", ""), **env},
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return output.read_text(encoding="utf-8")


def test_export_is_byte_identical_whatever_the_environment(tmp_path: Path) -> None:
    clean = _export(tmp_path / "clean.json")
    # A production-like shell (would disable the docs routes, or fail settings validation)
    # must not change the contract.
    polluted = _export(
        tmp_path / "polluted.json",
        APP_ENV="production",
        APP_BASE_URL="https://elsewhere.example",
        DEMO_MAX_ACTIVE="not-a-number",
    )

    assert clean == polluted
    assert clean.endswith("}\n")
    assert (
        clean == json.dumps(json.loads(clean), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    )


def test_export_keeps_problem_json_and_route_name_operation_ids(tmp_path: Path) -> None:
    schema = json.loads(_export(tmp_path / "openapi.json"))

    healthz = schema["paths"]["/api/v1/healthz"]["get"]
    assert healthz["operationId"] == "healthz"
    for status in ("422", "500"):
        assert set(healthz["responses"][status]["content"]) == {"application/problem+json"}
    # internal endpoints stay out of the contract
    assert "/api/v1/readyz" not in schema["paths"]
    assert "/api/v1/metrics" not in schema["paths"]


def test_committed_contract_is_up_to_date(tmp_path: Path) -> None:
    """Same check as CI's drift step, earlier: run `make openapi` and commit the result."""
    assert COMMITTED.read_text(encoding="utf-8") == _export(tmp_path / "openapi.json")
