"""Offline synthesis tests for the optional GitHub Actions ECR publisher IAM role."""

from __future__ import annotations

import aws_cdk as cdk
import pytest
from aws_cdk import aws_ecr as ecr
from aws_cdk.assertions import Template

from aws_infrastructure_template.config import InfrastructureConfig
from aws_infrastructure_template.config.schema import GitHubActionsDeployConfig
from aws_infrastructure_template.providers.cdk.constructs.github_ecr_publisher_role import (
    GitHubActionsEcrPublisherRoleConstruct,
)
from aws_infrastructure_template.providers.cdk.stacks import BackendStack, NetworkStack
from tests.conftest import make_config_dict

pytestmark = pytest.mark.synthesis

_OIDC_PROVIDER_ARN = "arn:aws:iam::111111111111:oidc-provider/token.actions.githubusercontent.com"
_REPOSITORY = "example-org/example-repo"
_OWNER_ID = "368289437"
_REPOSITORY_ID = "1518257784"
_IMMUTABLE_REPOSITORY = f"example-org@{_OWNER_ID}/example-repo@{_REPOSITORY_ID}"
_EXPECTED_PUBLISH_ACTIONS = [
    "ecr:BatchCheckLayerAvailability",
    "ecr:InitiateLayerUpload",
    "ecr:UploadLayerPart",
    "ecr:CompleteLayerUpload",
    "ecr:PutImage",
]


def _synthesize_backend(
    overrides: dict[str, object] | None = None,
) -> tuple[BackendStack, Template]:
    config = InfrastructureConfig.model_validate(make_config_dict(overrides=overrides))
    app = cdk.App()
    network = NetworkStack(app, config=config)
    stack = BackendStack(
        app,
        config=config,
        vpc=network.vpc,
        backend_security_group=network.backend_security_group,
    )
    return stack, Template.from_stack(stack)


def _find_role_policy_statements(
    template_json: dict[str, object],
    role_id: str,
) -> list[dict[str, object]]:
    resources = template_json["Resources"]
    assert isinstance(resources, dict)
    statements: list[dict[str, object]] = []
    for res in resources.values():
        if res.get("Type") != "AWS::IAM::Policy":
            continue
        roles = res["Properties"].get("Roles", [])
        if {"Ref": role_id} in roles:
            statements.extend(res["Properties"]["PolicyDocument"]["Statement"])
    return statements


def _make_publisher_stack(
    config: GitHubActionsDeployConfig,
) -> tuple[cdk.Stack, ecr.Repository, GitHubActionsEcrPublisherRoleConstruct]:
    app = cdk.App()
    stack = cdk.Stack(app, "TestEcrPublisherRoleStack")
    repository = ecr.Repository(stack, "Repo")
    construct = GitHubActionsEcrPublisherRoleConstruct(
        stack,
        "PublisherRole",
        config=config,
        repository=repository,
    )
    return stack, repository, construct


def test_publisher_role_construct_with_valid_branch_oidc_config() -> None:
    config = GitHubActionsDeployConfig(
        enabled=True,
        oidc_provider_arn=_OIDC_PROVIDER_ARN,
        repository=_REPOSITORY,
        branch="main",
    )
    stack, repository, construct = _make_publisher_stack(config)
    template = Template.from_stack(stack)

    template.resource_count_is("AWS::IAM::OIDCProvider", 0)
    template.resource_count_is("Custom::AWSCDKOpenIdConnectProvider", 0)
    template.resource_count_is("AWS::IAM::Role", 1)

    template_json = template.to_json()
    resources = template_json["Resources"]
    role_id = stack.get_logical_id(construct.role.node.default_child)
    repo_id = stack.get_logical_id(repository.node.default_child)

    assert resources[role_id]["Properties"]["AssumeRolePolicyDocument"] == {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Action": "sts:AssumeRoleWithWebIdentity",
                "Effect": "Allow",
                "Principal": {"Federated": _OIDC_PROVIDER_ARN},
                "Condition": {
                    "StringEquals": {
                        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                        "token.actions.githubusercontent.com:sub": (
                            f"repo:{_REPOSITORY}:ref:refs/heads/main"
                        ),
                    }
                },
            }
        ],
    }

    statements = _find_role_policy_statements(template_json, role_id)
    assert len(statements) == 2
    assert {
        "Effect": "Allow",
        "Action": "ecr:GetAuthorizationToken",
        "Resource": "*",
    } in statements
    assert {
        "Effect": "Allow",
        "Action": _EXPECTED_PUBLISH_ACTIONS,
        "Resource": {"Fn::GetAtt": [repo_id, "Arn"]},
    } in statements


def test_publisher_role_construct_with_github_environment() -> None:
    config = GitHubActionsDeployConfig(
        enabled=True,
        oidc_provider_arn=_OIDC_PROVIDER_ARN,
        repository=_REPOSITORY,
        github_environment="production",
    )
    stack, _, construct = _make_publisher_stack(config)
    template_json = Template.from_stack(stack).to_json()
    role_id = stack.get_logical_id(construct.role.node.default_child)

    assert template_json["Resources"][role_id]["Properties"]["AssumeRolePolicyDocument"] == {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Action": "sts:AssumeRoleWithWebIdentity",
                "Effect": "Allow",
                "Principal": {"Federated": _OIDC_PROVIDER_ARN},
                "Condition": {
                    "StringEquals": {
                        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                        "token.actions.githubusercontent.com:sub": (
                            f"repo:{_REPOSITORY}:environment:production"
                        ),
                    }
                },
            }
        ],
    }


@pytest.mark.parametrize(
    ("subject_kwargs", "expected_subject"),
    [
        (
            {"branch": "develop"},
            f"repo:{_IMMUTABLE_REPOSITORY}:ref:refs/heads/develop",
        ),
        (
            {"github_environment": "production"},
            f"repo:{_IMMUTABLE_REPOSITORY}:environment:production",
        ),
    ],
)
def test_publisher_role_construct_with_immutable_subject_ids(
    subject_kwargs: dict[str, str],
    expected_subject: str,
) -> None:
    config = GitHubActionsDeployConfig(
        enabled=True,
        oidc_provider_arn=_OIDC_PROVIDER_ARN,
        repository=_REPOSITORY,
        owner_id=_OWNER_ID,
        repository_id=_REPOSITORY_ID,
        **subject_kwargs,
    )
    stack, _, construct = _make_publisher_stack(config)
    template_json = Template.from_stack(stack).to_json()
    role_id = stack.get_logical_id(construct.role.node.default_child)

    assert template_json["Resources"][role_id]["Properties"]["AssumeRolePolicyDocument"] == {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Action": "sts:AssumeRoleWithWebIdentity",
                "Effect": "Allow",
                "Principal": {"Federated": _OIDC_PROVIDER_ARN},
                "Condition": {
                    "StringEquals": {
                        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                        "token.actions.githubusercontent.com:sub": expected_subject,
                    }
                },
            }
        ],
    }


@pytest.mark.parametrize(
    ("config_kwargs", "error_match"),
    [
        (
            {
                "enabled": False,
                "oidc_provider_arn": _OIDC_PROVIDER_ARN,
                "repository": _REPOSITORY,
                "branch": "main",
            },
            "requires github_actions.enabled=true",
        ),
        (
            {
                "enabled": True,
                "oidc_provider_arn": None,
                "repository": _REPOSITORY,
                "branch": "main",
            },
            "github_actions.oidc_provider_arn is required",
        ),
        (
            {
                "enabled": True,
                "oidc_provider_arn": _OIDC_PROVIDER_ARN,
                "repository": None,
                "branch": "main",
            },
            "github_actions.repository is required",
        ),
        (
            {
                "enabled": True,
                "oidc_provider_arn": _OIDC_PROVIDER_ARN,
                "repository": _REPOSITORY,
                "branch": None,
                "github_environment": None,
            },
            "branch or github_actions.github_environment is required",
        ),
    ],
)
def test_publisher_role_construct_rejects_disabled_or_missing_oidc_config(
    config_kwargs: dict[str, object],
    error_match: str,
) -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestInvalidPublisherRoleStack")
    repository = ecr.Repository(stack, "Repo")
    # Bypass schema validator to exercise the construct's own guards directly.
    config = GitHubActionsDeployConfig.model_construct(**config_kwargs)

    with pytest.raises(ValueError, match=error_match):
        GitHubActionsEcrPublisherRoleConstruct(
            stack,
            "PublisherRole",
            config=config,
            repository=repository,
        )

    Template.from_stack(stack).resource_count_is("AWS::IAM::Role", 0)


@pytest.mark.parametrize(
    "overrides",
    [
        {"enabled": True, "repository": _REPOSITORY, "branch": "main"},
        {
            "enabled": True,
            "oidc_provider_arn": "arn:aws:iam::111111111111:oidc-provider/example.com",
            "repository": _REPOSITORY,
            "branch": "main",
        },
        {
            "enabled": True,
            "oidc_provider_arn": _OIDC_PROVIDER_ARN,
            "repository": "not-a-valid-repo",
            "branch": "main",
        },
        {
            "enabled": True,
            "oidc_provider_arn": _OIDC_PROVIDER_ARN,
            "repository": _REPOSITORY,
            "branch": "refs/heads/main",
        },
    ],
)
def test_invalid_oidc_config_rejected_by_schema(overrides: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        InfrastructureConfig.model_validate(
            make_config_dict(overrides={"github_actions": overrides})
        )


def test_backend_stack_does_not_create_publisher_role_when_disabled() -> None:
    stack, template = _synthesize_backend()

    assert stack.github_ecr_publisher_role is None
    assert stack.github_deployer_role is None
    template.resource_count_is("AWS::IAM::OIDCProvider", 0)
    template.resource_count_is("AWS::IAM::Role", 2)
    assert "GitHubEcrPublisherRoleArn" not in template.to_json().get("Outputs", {})


def test_backend_stack_does_not_create_publisher_role_without_ecr() -> None:
    stack, template = _synthesize_backend(overrides={"registry": {"provider": "dockerhub"}})

    assert stack.ecr is None
    assert stack.github_ecr_publisher_role is None
    template.resource_count_is("AWS::IAM::Role", 0)
    assert "GitHubEcrPublisherRoleArn" not in template.to_json().get("Outputs", {})


def test_backend_stack_creates_publisher_role_permissions_and_output() -> None:
    stack, template = _synthesize_backend(
        overrides={
            "github_actions": {
                "enabled": True,
                "oidc_provider_arn": _OIDC_PROVIDER_ARN,
                "repository": _REPOSITORY,
                "branch": "example-branch",
            }
        }
    )

    assert stack.ecr is not None
    assert stack.github_deployer_role is not None
    assert stack.github_ecr_publisher_role is not None

    template.resource_count_is("AWS::IAM::OIDCProvider", 0)
    template.resource_count_is("Custom::AWSCDKOpenIdConnectProvider", 0)
    # Execution role + task role + deployer role + ECR publisher role.
    template.resource_count_is("AWS::IAM::Role", 4)

    template_json = template.to_json()
    resources = template_json["Resources"]
    publisher_role_id = stack.get_logical_id(
        stack.github_ecr_publisher_role.role.node.default_child
    )
    repo_id = stack.get_logical_id(stack.ecr.repository.node.default_child)

    assert resources[publisher_role_id]["Properties"]["AssumeRolePolicyDocument"] == {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Action": "sts:AssumeRoleWithWebIdentity",
                "Effect": "Allow",
                "Principal": {"Federated": _OIDC_PROVIDER_ARN},
                "Condition": {
                    "StringEquals": {
                        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                        "token.actions.githubusercontent.com:sub": (
                            f"repo:{_REPOSITORY}:ref:refs/heads/example-branch"
                        ),
                    }
                },
            }
        ],
    }

    statements = _find_role_policy_statements(template_json, publisher_role_id)
    assert len(statements) == 2
    assert {
        "Effect": "Allow",
        "Action": "ecr:GetAuthorizationToken",
        "Resource": "*",
    } in statements
    assert {
        "Effect": "Allow",
        "Action": _EXPECTED_PUBLISH_ACTIONS,
        "Resource": {"Fn::GetAtt": [repo_id, "Arn"]},
    } in statements

    outputs = template_json.get("Outputs", {})
    assert outputs["GitHubEcrPublisherRoleArn"]["Value"] == {
        "Fn::GetAtt": [publisher_role_id, "Arn"]
    }
    assert "GitHubDeployerRoleArn" in outputs


def test_backend_stack_creates_both_roles_with_immutable_subject_ids() -> None:
    stack, template = _synthesize_backend(
        overrides={
            "github_actions": {
                "enabled": True,
                "oidc_provider_arn": _OIDC_PROVIDER_ARN,
                "repository": _REPOSITORY,
                "owner_id": _OWNER_ID,
                "repository_id": _REPOSITORY_ID,
                "branch": "develop",
            }
        }
    )

    assert stack.github_deployer_role is not None
    assert stack.github_ecr_publisher_role is not None

    resources = template.to_json()["Resources"]
    expected_policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Action": "sts:AssumeRoleWithWebIdentity",
                "Effect": "Allow",
                "Principal": {"Federated": _OIDC_PROVIDER_ARN},
                "Condition": {
                    "StringEquals": {
                        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                        "token.actions.githubusercontent.com:sub": (
                            f"repo:{_IMMUTABLE_REPOSITORY}:ref:refs/heads/develop"
                        ),
                    }
                },
            }
        ],
    }

    deployer_role_id = stack.get_logical_id(stack.github_deployer_role.role.node.default_child)
    publisher_role_id = stack.get_logical_id(
        stack.github_ecr_publisher_role.role.node.default_child
    )
    assert resources[deployer_role_id]["Properties"]["AssumeRolePolicyDocument"] == expected_policy
    assert resources[publisher_role_id]["Properties"]["AssumeRolePolicyDocument"] == expected_policy


def test_backend_stack_with_github_actions_enabled_and_dockerhub_fails_without_publisher_role() -> (
    None
):
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "registry": {"provider": "dockerhub"},
                "github_actions": {
                    "enabled": True,
                    "oidc_provider_arn": _OIDC_PROVIDER_ARN,
                    "repository": _REPOSITORY,
                    "branch": "main",
                },
            }
        )
    )
    app = cdk.App()
    network = NetworkStack(app, config=config)

    with pytest.raises(ValueError, match="requires an ECS Fargate service backed by ECR"):
        BackendStack(
            app,
            config=config,
            vpc=network.vpc,
            backend_security_group=network.backend_security_group,
        )
