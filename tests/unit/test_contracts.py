"""Unit tests for the stable contract, import isolation, and Terraform boundary."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from aws_infrastructure_template.config import (
    CDK_DEFAULT_ACCOUNT_ENV,
    CDK_DEFAULT_REGION_ENV,
    ConfigValidationError,
    InfrastructureConfig,
    export_json_schema,
)
from aws_infrastructure_template.contracts import (
    CONFIG_SCHEMA_VERSION,
    CONTRACT_VERSION,
    build_manifest,
    enabled_components,
    requires_shared_network,
    stack_id,
    standard_tags,
)
from tests.conftest import REPO_ROOT, SCHEMA_FILE, make_config_dict

FORBIDDEN_IMPORTS = ("aws_cdk", "constructs", "terraform", "cdktf")


def _imported_roots(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_config_and_contracts_have_no_iac_provider_imports() -> None:
    src_root = REPO_ROOT / "src" / "aws_infrastructure_template"
    isolated_dirs = [src_root / "config", src_root / "contracts"]

    for directory in isolated_dirs:
        py_files = sorted(directory.rglob("*.py"))
        assert py_files, f"Expected Python files in {directory}"
        for py_file in py_files:
            imported = _imported_roots(py_file)
            violations = imported.intersection(FORBIDDEN_IMPORTS)
            assert not violations, f"{py_file} imports forbidden provider modules: {violations}"


def test_terraform_provider_is_documentation_only_placeholder() -> None:
    terraform_dir = REPO_ROOT / "src" / "aws_infrastructure_template" / "providers" / "terraform"
    entries = sorted(p.name for p in terraform_dir.iterdir())
    assert entries == ["README.md"]


def test_stack_naming_and_standard_tags(dev_config: InfrastructureConfig) -> None:
    assert stack_id("sample-app", "development", "backend") == "sample-app-development-backend"
    assert stack_id("sample-app", "development", "network") == "sample-app-development-network"
    assert enabled_components(dev_config) == ("network", "frontend", "backend", "database")
    assert requires_shared_network(dev_config) is True

    tags = standard_tags(dev_config)
    assert tags["Owner"] == "platform-team"
    assert tags["ManagedBy"] == "aws-infrastructure-template"
    assert tags["Project"] == "sample-app"
    assert tags["Environment"] == "development"
    assert tags["IacProvider"] == "cdk"
    assert tags["ContractVersion"] == CONTRACT_VERSION


def test_deployment_manifest_marks_disabled_components() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(overrides={"database": {"enabled": False}})
    )
    manifest = build_manifest(config)

    assert manifest.contract_version == CONTRACT_VERSION
    assert manifest.schema_version == CONFIG_SCHEMA_VERSION
    by_component = {stack.component: stack for stack in manifest.stacks}
    assert set(by_component) == {"network", "frontend", "backend", "database"}
    assert by_component["network"].enabled is True
    assert by_component["network"].planned_outputs == ("vpc_id",)
    assert by_component["frontend"].enabled is True
    assert by_component["backend"].enabled is True
    assert by_component["database"].enabled is False
    assert by_component["database"].planned_outputs == ()


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        (
            {
                "frontend": {"enabled": True},
                "backend": {"enabled": False},
                "database": {"enabled": False},
            },
            False,
        ),
        (
            {
                "backend": {"enabled": True},
                "database": {"enabled": False},
                "deployment": {"provider": "ec2"},
            },
            False,
        ),
        (
            {
                "backend": {"enabled": True},
                "database": {"enabled": False},
                "deployment": {"provider": "ecs"},
            },
            True,
        ),
        (
            {
                "backend": {"enabled": False},
                "database": {"enabled": True},
                "deployment": {"provider": "ec2"},
            },
            True,
        ),
    ],
)
def test_requires_shared_network(overrides: dict[str, object], expected: bool) -> None:
    config = InfrastructureConfig.model_validate(make_config_dict(overrides=overrides))
    assert requires_shared_network(config) is expected


def test_deployment_manifest_resolves_aws_target_and_fails_when_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = make_config_dict()
    data.pop("aws")
    config = InfrastructureConfig.model_validate(data)

    monkeypatch.delenv(CDK_DEFAULT_ACCOUNT_ENV, raising=False)
    monkeypatch.delenv(CDK_DEFAULT_REGION_ENV, raising=False)
    with pytest.raises(ConfigValidationError):
        build_manifest(config)

    monkeypatch.setenv(CDK_DEFAULT_ACCOUNT_ENV, "777777777777")
    monkeypatch.setenv(CDK_DEFAULT_REGION_ENV, "eu-central-1")
    manifest = build_manifest(config)
    assert manifest.aws_account_id == "777777777777"
    assert manifest.aws_region == "eu-central-1"
    assert all(stack.account_id == "777777777777" for stack in manifest.stacks)
    assert all(stack.region == "eu-central-1" for stack in manifest.stacks)


def test_committed_json_schema_matches_python_model() -> None:
    assert SCHEMA_FILE.is_file(), f"Missing schema file: {SCHEMA_FILE}"
    on_disk = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    generated = export_json_schema()
    assert on_disk == generated
