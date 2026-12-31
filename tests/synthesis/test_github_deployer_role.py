"""Offline synthesis tests for the optional GitHub Actions ECS deployer IAM role."""

from __future__ import annotations

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Template

from aws_infrastructure_template.config import InfrastructureConfig
from aws_infrastructure_template.providers.cdk.stacks import BackendStack, NetworkStack
from tests.conftest import make_config_dict

pytestmark = pytest.mark.synthesis

_OIDC_PROVIDER_ARN = "arn:aws:iam::111111111111:oidc-provider/token.actions.githubusercontent.com"
_REPOSITORY = "example-org/example-repo"
_OWNER_ID = "368289437"
_REPOSITORY_ID = "1518257784"
_IMMUTABLE_REPOSITORY = f"example-org@{_OWNER_ID}/example-repo@{_REPOSITORY_ID}"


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


def _find_deployer_policy_statements(
    template_json: dict[str, object],
    deployer_role_id: str,
) -> list[dict[str, object]]:
    resources = template_json["Resources"]
    assert isinstance(resources, dict)
    statements: list[dict[str, object]] = []
    for res in resources.values():
        if res.get("Type") != "AWS::IAM::Policy":
            continue
        roles = res["Properties"].get("Roles", [])
        if {"Ref": deployer_role_id} in roles:
            statements.extend(res["Properties"]["PolicyDocument"]["Statement"])
    return statements


def test_deployer_role_not_created_when_disabled() -> None:
    stack, template = _synthesize_backend()

    assert stack.github_deployer_role is None
    template.resource_count_is("AWS::IAM::OIDCProvider", 0)
    template.resource_count_is("AWS::IAM::Role", 2)
    assert "GitHubDeployerRoleArn" not in template.to_json().get("Outputs", {})


@pytest.mark.parametrize(
    ("subject_override", "expected_subject"),
    [
        ({"branch": "example-branch"}, f"repo:{_REPOSITORY}:ref:refs/heads/example-branch"),
        ({"github_environment": "example-env"}, f"repo:{_REPOSITORY}:environment:example-env"),
        (
            {
                "owner_id": _OWNER_ID,
                "repository_id": _REPOSITORY_ID,
                "branch": "example-branch",
            },
            f"repo:{_IMMUTABLE_REPOSITORY}:ref:refs/heads/example-branch",
        ),
        (
            {
                "owner_id": _OWNER_ID,
                "repository_id": _REPOSITORY_ID,
                "github_environment": "example-env",
            },
            f"repo:{_IMMUTABLE_REPOSITORY}:environment:example-env",
        ),
    ],
)
def test_deployer_role_trust_policy_permissions_and_output(
    subject_override: dict[str, str],
    expected_subject: str,
) -> None:
    stack, template = _synthesize_backend(
        overrides={
            "github_actions": {
                "enabled": True,
                "oidc_provider_arn": _OIDC_PROVIDER_ARN,
                "repository": _REPOSITORY,
                **subject_override,
            }
        }
    )

    assert stack.github_deployer_role is not None
    assert stack.task_definition is not None
    assert stack.service is not None

    # Must import existing OIDC provider and never create another one.
    template.resource_count_is("AWS::IAM::OIDCProvider", 0)
    template.resource_count_is("Custom::AWSCDKOpenIdConnectProvider", 0)
    # Execution role + task role + deployer role + ECR publisher role.
    template.resource_count_is("AWS::IAM::Role", 4)

    template_json = template.to_json()
    resources = template_json["Resources"]
    deployer_role_id = stack.get_logical_id(stack.github_deployer_role.role.node.default_child)
    deployer_role = resources[deployer_role_id]

    assert deployer_role["Properties"]["AssumeRolePolicyDocument"] == {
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

    service_id = stack.get_logical_id(stack.service.service.node.default_child)
    execution_role_id = stack.get_logical_id(
        stack.task_definition.execution_role.node.default_child
    )
    task_role = stack.task_definition.task_definition.task_role
    assert task_role is not None
    task_role_id = stack.get_logical_id(task_role.node.default_child)

    statements = _find_deployer_policy_statements(template_json, deployer_role_id)
    assert len(statements) == 3

    all_actions: set[str] = set()
    for stmt in statements:
        actions = stmt["Action"]
        action_list = actions if isinstance(actions, list) else [actions]
        all_actions.update(action_list)

    assert all_actions == {
        "ecs:RegisterTaskDefinition",
        "ecs:DescribeTaskDefinition",
        "ecs:UpdateService",
        "ecs:DescribeServices",
        "iam:PassRole",
    }
    assert not any(action.startswith("ecr:") for action in all_actions)

    by_sid = {stmt["Sid"]: stmt for stmt in statements}
    assert by_sid["EcsTaskDefinitionDeployment"] == {
        "Sid": "EcsTaskDefinitionDeployment",
        "Effect": "Allow",
        "Action": ["ecs:RegisterTaskDefinition", "ecs:DescribeTaskDefinition"],
        "Resource": "*",
    }
    assert by_sid["EcsServiceDeployment"] == {
        "Sid": "EcsServiceDeployment",
        "Effect": "Allow",
        "Action": ["ecs:UpdateService", "ecs:DescribeServices"],
        "Resource": {"Ref": service_id},
    }
    assert by_sid["PassTaskRolesToEcsTasks"] == {
        "Sid": "PassTaskRolesToEcsTasks",
        "Effect": "Allow",
        "Action": "iam:PassRole",
        "Resource": [
            {"Fn::GetAtt": [execution_role_id, "Arn"]},
            {"Fn::GetAtt": [task_role_id, "Arn"]},
        ],
        "Condition": {
            "StringEquals": {
                "iam:PassedToService": "ecs-tasks.amazonaws.com",
            }
        },
    }

    outputs = template_json.get("Outputs", {})
    assert outputs["GitHubDeployerRoleArn"]["Value"] == {"Fn::GetAtt": [deployer_role_id, "Arn"]}


@pytest.mark.parametrize(
    "overrides",
    [
        {"deployment": {"provider": "ec2"}},
        {"deployment": {"provider": "ecs", "ecs": {"launch_type": "EC2"}}},
        {"registry": {"provider": "dockerhub"}},
        {"deployment": {"provider": "ecs", "ecs": {"create_service": False}}},
    ],
)
def test_deployer_role_requires_ecr_backed_fargate_service(
    overrides: dict[str, object],
) -> None:
    merged_overrides = {
        **overrides,
        "github_actions": {
            "enabled": True,
            "oidc_provider_arn": _OIDC_PROVIDER_ARN,
            "repository": _REPOSITORY,
            "branch": "example-branch",
        },
    }
    config = InfrastructureConfig.model_validate(make_config_dict(overrides=merged_overrides))
    app = cdk.App()
    network = NetworkStack(app, config=config)

    with pytest.raises(ValueError, match="requires an ECS Fargate service backed by ECR"):
        BackendStack(
            app,
            config=config,
            vpc=network.vpc,
            backend_security_group=network.backend_security_group,
        )
