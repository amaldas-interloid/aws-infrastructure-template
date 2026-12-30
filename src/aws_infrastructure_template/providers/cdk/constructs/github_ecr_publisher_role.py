"""IAM role for GitHub Actions to publish images to ECR via OIDC."""

from __future__ import annotations

from aws_cdk import aws_ecr as ecr
from aws_cdk import aws_iam as iam
from constructs import Construct

from aws_infrastructure_template.config.schema import GitHubActionsDeployConfig

_GITHUB_OIDC_ISSUER_HOST = "token.actions.githubusercontent.com"
_GITHUB_OIDC_AUDIENCE = "sts.amazonaws.com"


class GitHubActionsEcrPublisherRoleConstruct(Construct):
    """Application-specific IAM role for GitHub Actions ECR image publishing."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        config: GitHubActionsDeployConfig,
        repository: ecr.IRepository,
    ) -> None:
        super().__init__(scope, construct_id)

        if not config.enabled:
            raise ValueError(
                "GitHubActionsEcrPublisherRoleConstruct requires github_actions.enabled=true."
            )
        if config.oidc_provider_arn is None:
            raise ValueError("github_actions.oidc_provider_arn is required.")
        if config.repository is None:
            raise ValueError("github_actions.repository is required.")

        if config.branch is not None:
            trusted_subject = f"repo:{config.repository}:ref:refs/heads/{config.branch}"
        elif config.github_environment is not None:
            trusted_subject = f"repo:{config.repository}:environment:{config.github_environment}"
        else:
            raise ValueError(
                "Either github_actions.branch or github_actions.github_environment is required."
            )

        oidc_provider = iam.OidcProviderNative.from_oidc_provider_arn(
            self,
            "OidcProvider",
            config.oidc_provider_arn,
        )

        principal = iam.OpenIdConnectPrincipal(
            oidc_provider,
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
                "GitHub Actions OIDC role for publishing images to the application ECR repository."
            ),
        )

        self.role.add_to_policy(
            iam.PolicyStatement(
                actions=["ecr:GetAuthorizationToken"],
                resources=["*"],
            )
        )

        self.role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "ecr:BatchCheckLayerAvailability",
                    "ecr:InitiateLayerUpload",
                    "ecr:UploadLayerPart",
                    "ecr:CompleteLayerUpload",
                    "ecr:PutImage",
                ],
                resources=[repository.repository_arn],
            )
        )
