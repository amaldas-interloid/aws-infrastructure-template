"""Offline synthesis tests for the account-level GitHub Actions OIDC provider stack."""

from __future__ import annotations

import json
from pathlib import Path

import app as root_app
import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

from aws_infrastructure_template.config import (
    CDK_DEFAULT_ACCOUNT_ENV,
    CDK_DEFAULT_REGION_ENV,
    InfrastructureConfig,
)
from aws_infrastructure_template.providers.cdk import build_app
from aws_infrastructure_template.providers.cdk.stacks import GitHubOidcProviderStack
from aws_infrastructure_template.providers.cdk.stacks.github_oidc_stack import (
    GITHUB_OIDC_CLIENT_IDS,
    GITHUB_OIDC_STACK_NAME,
    GITHUB_OIDC_URL,
)

pytestmark = pytest.mark.synthesis


def _assert_single_github_oidc_provider(template: Template) -> None:
    template.resource_count_is("AWS::IAM::OIDCProvider", 1)
    template.resource_count_is("Custom::AWSCDKOpenIdConnectProvider", 0)
    template.resource_count_is("AWS::Lambda::Function", 0)
    template.resource_count_is("AWS::IAM::Role", 0)

    template.has_resource(
        "AWS::IAM::OIDCProvider",
        {
            "DeletionPolicy": "Retain",
            "UpdateReplacePolicy": "Retain",
            "Properties": {
                "Url": GITHUB_OIDC_URL,
                "ClientIdList": list(GITHUB_OIDC_CLIENT_IDS),
                "ThumbprintList": Match.absent(),
            },
        },
    )

    template_json = template.to_json()
    resources = template_json["Resources"]
    assert len(resources) == 1
    provider_id = next(iter(resources))
    outputs = template_json.get("Outputs", {})
    assert outputs["OidcProviderArn"]["Value"] == {"Ref": provider_id}


def test_github_oidc_provider_stack_synthesizes_independently() -> None:
    app = cdk.App()
    stack = GitHubOidcProviderStack(app)

    assert stack.stack_name == GITHUB_OIDC_STACK_NAME
    assert stack.termination_protection is True
    assert stack.tags.tag_values()["Scope"] == "account"
    assert "Project" not in stack.tags.tag_values()
    assert "Environment" not in stack.tags.tag_values()

    template = Template.from_stack(stack)
    _assert_single_github_oidc_provider(template)


def test_github_oidc_provider_stack_binds_explicit_environment() -> None:
    app = cdk.App()
    stack = GitHubOidcProviderStack(
        app,
        env=cdk.Environment(account="111111111111", region="us-east-1"),
    )

    assert stack.account == "111111111111"
    assert stack.region == "us-east-1"
    _assert_single_github_oidc_provider(Template.from_stack(stack))


def test_build_app_excludes_github_oidc_provider(
    dev_config: InfrastructureConfig,
    tmp_path: Path,
) -> None:
    app = build_app(dev_config, outdir=str(tmp_path / "cdk-out-app-only"))
    assembly = app.synth()

    assert GITHUB_OIDC_STACK_NAME not in [stack.id for stack in assembly.stacks]
    for artifact in assembly.stacks:
        template = Template.from_json(artifact.template)
        template.resource_count_is("AWS::IAM::OIDCProvider", 0)


@pytest.mark.parametrize(
    ("env_name", "expected_account", "expected_region"),
    [
        ("development", "111111111111", "us-east-1"),
        ("production", "333333333333", "ap-south-1"),
    ],
)
def test_root_app_registers_single_account_level_oidc_stack(
    env_name: str,
    expected_account: str,
    expected_region: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(CDK_DEFAULT_ACCOUNT_ENV, expected_account)
    monkeypatch.setenv(CDK_DEFAULT_REGION_ENV, expected_region)
    outdir = tmp_path / f"cdk-out-root-{env_name}"

    original_app = cdk.App
    monkeypatch.setattr(
        root_app.cdk,
        "App",
        lambda: original_app(outdir=str(outdir), context={"env": env_name}),
    )
    root_app.main()

    manifest = json.loads((outdir / "manifest.json").read_text(encoding="utf-8"))
    stack_artifacts = {
        stack_id: artifact
        for stack_id, artifact in manifest["artifacts"].items()
        if artifact["type"] == "aws:cloudformation:stack"
    }

    assert GITHUB_OIDC_STACK_NAME in stack_artifacts
    oidc_artifact = stack_artifacts[GITHUB_OIDC_STACK_NAME]
    assert oidc_artifact["environment"] == f"aws://{expected_account}/{expected_region}"
    oidc_template = json.loads(
        (outdir / oidc_artifact["properties"]["templateFile"]).read_text(encoding="utf-8")
    )
    _assert_single_github_oidc_provider(Template.from_json(oidc_template))

    backend_ids = [stack_id for stack_id in stack_artifacts if stack_id.endswith("-backend")]
    assert len(backend_ids) == 1
    backend_template = json.loads(
        (outdir / stack_artifacts[backend_ids[0]]["properties"]["templateFile"]).read_text(
            encoding="utf-8"
        )
    )
    Template.from_json(backend_template).resource_count_is("AWS::IAM::OIDCProvider", 0)
