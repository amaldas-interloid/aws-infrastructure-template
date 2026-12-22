"""Unit tests for the offline CLI interface."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aws_infrastructure_template.cli import main
from aws_infrastructure_template.contracts import CONTRACT_VERSION
from tests.conftest import ENVIRONMENTS_DIR


def test_cli_validate_succeeds_for_valid_config(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = main(["validate", str(ENVIRONMENTS_DIR / "development.yaml")])
    captured = capsys.readouterr()

    assert exit_code == 0
    payload = json.loads(captured.out)
    assert payload["valid"] is True
    assert payload["contract_version"] == CONTRACT_VERSION
    assert payload["environment"] == "development"


def test_cli_validate_fails_cleanly_for_missing_file(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = main(["validate", str(tmp_path / "nope.yaml")])
    captured = capsys.readouterr()

    assert exit_code == 1
    payload = json.loads(captured.err)
    assert payload["valid"] is False
    assert "not found" in payload["error"]


def test_cli_describe_emits_manifest(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = main(["describe", str(ENVIRONMENTS_DIR / "production.yaml")])
    captured = capsys.readouterr()

    assert exit_code == 0
    manifest = json.loads(captured.out)
    assert manifest["contract_version"] == CONTRACT_VERSION
    assert manifest["environment"] == "production"
    assert len(manifest["stacks"]) == 3
    assert manifest["aws_account_id"] == "333333333333"


def test_cli_export_schema_writes_file(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    target = tmp_path / "schema.json"
    exit_code = main(["export-schema", "--output", str(target)])
    captured = capsys.readouterr()

    assert exit_code == 0
    assert target.is_file()
    written = json.loads(captured.out)
    assert written["written"] == str(target)
    schema = json.loads(target.read_text(encoding="utf-8"))
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
