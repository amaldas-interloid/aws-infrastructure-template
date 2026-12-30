"""Reusable IAM role construct for GitHub Actions ECS deployments via OIDC."""

from __future__ import annotations

from aws_cdk import aws_ecs as ecs
from aws_cdk import aws_iam as iam
from constructs import Construct

from aws_infrastructure_template.config.schema import GitHubActionsDeployConfig

_GITHUB_OIDC_ISSUER_HOST = "token.actions.githubusercontent.com"
_GITHUB_OIDC_AUDIENCE = "sts.amazonaws.com"


def _build_trusted_subject(config: GitHubActionsDeployConfig) -> str:
    if config.repository is None:
        raise ValueError("github_actions.repository is required to build the OIDC trust policy.")
    if config.branch is not None:
        return f"repo:{config.repository}:ref:refs/heads/{config.branch}"
    if config.github_environment is not None:
        return f"repo:{config.repository}:environment:{config.github_environment}"
    raise ValueError(
        "Either github_actions.branch or github_actions.github_environment is required "
        "to build the OIDC trust policy."
    )


class GitHubActionsEcsDeployerRoleConstruct(Construct):
    """Application-specific IAM role assumed by GitHub Actions to deploy an ECS service."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        config: GitHubActionsDeployConfig,
        task_definition: ecs.FargateTaskDefinition,
        service: ecs.FargateService,
    ) -> None:
        super().__init__(scope, construct_id)

        if not config.enabled:
            raise ValueError(
                "GitHubActionsEcsDeployerRoleConstruct requires github_actions.enabled=true."
            )
        if config.oidc_provider_arn is None:
            raise ValueError(
                "github_actions.oidc_provider_arn is required when github_actions.enabled=true."
            )

        trusted_subject = _build_trusted_subject(config)
        self.oidc_provider = iam.OidcProviderNative.from_oidc_provider_arn(
            self,
            "OidcProvider",
            config.oidc_provider_arn,
        )

        principal = iam.OpenIdConnectPrincipal(
            self.oidc_provider,
            conditions={
                "StringEquals": {
                    f"{_GITHUB_OIDC_ISSUER_HOST}:aud": _GITHUB_OIDC_AUDIENCE,
                    f"{_GITHUB_OIDC_ISSUER_HOST}:sub": trusted_subject,
                }
            },
        )

        self.role = iam.Role(
            self,
            "Role",
            assumed_by=principal,
            description=(
                "GitHub Actions OIDC deployer role scoped to ECS task definition registration "
                "and service updates (no ECR push permissions)."
            ),
        )

        # AWS IAM does not support resource-level permissions for RegisterTaskDefinition
        # or DescribeTaskDefinition.
        self.role.add_to_policy(
            iam.PolicyStatement(
                sid="EcsTaskDefinitionDeployment",
                actions=[
                    "ecs:RegisterTaskDefinition",
                    "ecs:DescribeTaskDefinition",
                ],
                resources=["*"],
            )
        )

        self.role.add_to_policy(
            iam.PolicyStatement(
                sid="EcsServiceDeployment",
                actions=[
                    "ecs:UpdateService",
                    "ecs:DescribeServices",
                ],
                resources=[service.service_arn],
            )
        )

        passable_role_arns: list[str] = []
        if task_definition.execution_role is not None:
            passable_role_arns.append(task_definition.execution_role.role_arn)
        if task_definition.task_role is not None:
            passable_role_arns.append(task_definition.task_role.role_arn)

        if passable_role_arns:
            self.role.add_to_policy(
                iam.PolicyStatement(
                    sid="PassTaskRolesToEcsTasks",
                    actions=["iam:PassRole"],
                    resources=passable_role_arns,
                    conditions={
                        "StringEquals": {
                            "iam:PassedToService": "ecs-tasks.amazonaws.com",
                        }
                    },
                )
            )
