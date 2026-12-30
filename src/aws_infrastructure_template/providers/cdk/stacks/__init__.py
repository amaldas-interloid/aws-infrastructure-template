"""Independently testable AWS CDK stacks (scaffold phase: zero AWS resources)."""

from aws_infrastructure_template.providers.cdk.stacks.backend_stack import BackendStack
from aws_infrastructure_template.providers.cdk.stacks.base import BaseInfraStack
from aws_infrastructure_template.providers.cdk.stacks.database_stack import DatabaseStack
from aws_infrastructure_template.providers.cdk.stacks.frontend_stack import FrontendStack
from aws_infrastructure_template.providers.cdk.stacks.github_oidc_stack import (
    GitHubOidcProviderStack,
)
from aws_infrastructure_template.providers.cdk.stacks.network_stack import NetworkStack

__all__ = [
    "BackendStack",
    "BaseInfraStack",
    "DatabaseStack",
    "FrontendStack",
    "GitHubOidcProviderStack",
    "NetworkStack",
]
