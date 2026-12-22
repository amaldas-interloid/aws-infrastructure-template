"""End-to-end offline CDK cloud assembly synthesis tests using dummy accounts."""

from __future__ import annotations

from pathlib import Path

import pytest
from aws_cdk.assertions import Template

from aws_infrastructure_template.config import InfrastructureConfig, load_config
from aws_infrastructure_template.contracts import InfraProvider
from aws_infrastructure_template.providers.cdk import CdkProvider, build_app
from tests.conftest import ENVIRONMENTS_DIR, make_config_dict

pytestmark = pytest.mark.synthesis


@pytest.mark.parametrize(
    ("env_name", "expected_account"),
    [
        ("development", "111111111111"),
        ("staging", "222222222222"),
        ("production", "333333333333"),
    ],
)
def test_environment_assembly_synthesizes_zero_aws_resources(
    env_name: str,
    expected_account: str,
    tmp_path: Path,
) -> None:
    config = load_config(ENVIRONMENTS_DIR / f"{env_name}.yaml")
    outdir = tmp_path / f"cdk-out-{env_name}"
    app = build_app(config, outdir=str(outdir))
    assembly = app.synth()

    expected_stacks = sorted(
        [
            f"sample-app-{env_name}-frontend",
            f"sample-app-{env_name}-backend",
            f"sample-app-{env_name}-database",
        ]
    )
    stack_artifacts = assembly.stacks
    assert sorted(stack.id for stack in stack_artifacts) == expected_stacks

    for artifact in stack_artifacts:
        assert artifact.environment.account == expected_account
        assert artifact.environment.region == "us-east-1"
        template = Template.from_json(artifact.template)
        if artifact.id == f"sample-app-{env_name}-backend":
            template.resource_count_is("AWS::ECR::Repository", 1)
            assert len(artifact.template.get("Resources", {})) == 1
            template.has_resource_properties(
                "AWS::ECR::Repository",
                {
                    "ImageScanningConfiguration": {"ScanOnPush": True},
                    "ImageTagMutability": "IMMUTABLE",
                },
            )
        else:
            assert artifact.template.get("Resources", {}) == {}, (
                f"Stack {artifact.id} unexpectedly generated AWS resources: "
                f"{artifact.template.get('Resources')}"
            )


def test_only_enabled_components_produce_stacks(tmp_path: Path) -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "frontend": {"enabled": False},
                "database": {"enabled": False},
            }
        )
    )
    app = build_app(config, outdir=str(tmp_path / "backend-only"))
    assembly = app.synth()
    assert [stack.id for stack in assembly.stacks] == ["sample-app-development-backend"]
    backend_template = Template.from_json(assembly.stacks[0].template)
    backend_template.resource_count_is("AWS::ECR::Repository", 1)
    assert len(assembly.stacks[0].template.get("Resources", {})) == 1
    backend_template.has_resource_properties(
        "AWS::ECR::Repository",
        {
            "ImageScanningConfiguration": {"ScanOnPush": True},
            "ImageTagMutability": "IMMUTABLE",
        },
    )


def test_full_app_synthesis_with_dockerhub_creates_no_ecr_repository(tmp_path: Path) -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(overrides={"registry": {"provider": "dockerhub"}})
    )
    app = build_app(config, outdir=str(tmp_path / "cdk-out-dockerhub"))
    assembly = app.synth()

    expected_stacks = sorted(
        [
            "sample-app-development-frontend",
            "sample-app-development-backend",
            "sample-app-development-database",
        ]
    )
    assert sorted(stack.id for stack in assembly.stacks) == expected_stacks

    for artifact in assembly.stacks:
        template = Template.from_json(artifact.template)
        template.resource_count_is("AWS::ECR::Repository", 0)
        assert artifact.template.get("Resources", {}) == {}, (
            f"Stack {artifact.id} unexpectedly generated AWS resources: "
            f"{artifact.template.get('Resources')}"
        )


def test_cdk_provider_conforms_to_protocol_and_rejects_terraform() -> None:
    provider = CdkProvider()
    assert isinstance(provider, InfraProvider)
    assert provider.name == "cdk"

    tf_config = InfrastructureConfig.model_validate(
        make_config_dict(overrides={"iac_provider": "terraform"})
    )
    with pytest.raises(ValueError, match="cannot handle iac_provider='terraform'"):
        build_app(tf_config)
