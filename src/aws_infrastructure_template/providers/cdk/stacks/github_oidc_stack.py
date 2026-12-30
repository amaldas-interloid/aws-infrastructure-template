"""Account-level GitHub Actions IAM OpenID Connect provider stack."""

from __future__ import annotations

import aws_cdk as cdk
from aws_cdk import aws_iam as iam
from constructs import Construct

from aws_infrastructure_template.contracts.version import CONTRACT_VERSION

GITHUB_OIDC_STACK_NAME = "github-actions-oidc-provider"
GITHUB_OIDC_URL = "https://token.actions.githubusercontent.com"
GITHUB_OIDC_CLIENT_IDS = ("sts.amazonaws.com",)


class GitHubOidcProviderStack(cdk.Stack):
    """Account-level stack owning the GitHub Actions IAM OIDC identity provider.

    This stack is intentionally separate from ``BaseInfraStack`` and ``build_app()``
    because IAM OIDC providers are account-global resources and must not be created
    once per application or environment.
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str = GITHUB_OIDC_STACK_NAME,
        *,
        env: cdk.Environment | None = None,
    ) -> None:
        super().__init__(
            scope,
            construct_id,
            env=env,
            description="Account-level GitHub Actions IAM OIDC identity provider.",
            tags={
                "ManagedBy": "aws-infrastructure-template",
                "Scope": "account",
                "IacProvider": "cdk",
                "ContractVersion": CONTRACT_VERSION,
            },
            termination_protection=True,
            synthesizer=cdk.DefaultStackSynthesizer(generate_bootstrap_version_rule=False),
        )
        self.template_options.metadata = {
            "aws-infrastructure-template": {
                "contract_version": CONTRACT_VERSION,
                "scope": "account",
                "iac_provider": "cdk",
            }
        }

        # Omitting `thumbprints` avoids hardcoding certificate hashes and delegates
        # thumbprint retrieval/validation directly to AWS IAM via the native
        # AWS::IAM::OIDCProvider CloudFormation resource (no custom resource Lambda).
        self.provider = iam.OidcProviderNative(
            self,
            "GitHubActionsOidcProvider",
            url=GITHUB_OIDC_URL,
            client_ids=list(GITHUB_OIDC_CLIENT_IDS),
            removal_policy=cdk.RemovalPolicy.RETAIN,
        )

        cdk.CfnOutput(
            self,
            "OidcProviderArn",
            value=self.provider.oidc_provider_arn,
            description="ARN of the account-level GitHub Actions IAM OIDC provider.",
        )
