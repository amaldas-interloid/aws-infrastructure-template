"""Independently testable AWS CDK stacks (scaffold phase: zero AWS resources)."""

from aws_infrastructure_template.providers.cdk.stacks.backend_stack import BackendStack
from aws_infrastructure_template.providers.cdk.stacks.base import BaseInfraStack
from aws_infrastructure_template.providers.cdk.stacks.database_stack import DatabaseStack
from aws_infrastructure_template.providers.cdk.stacks.frontend_stack import FrontendStack

__all__ = [
    "BackendStack",
    "BaseInfraStack",
    "DatabaseStack",
    "FrontendStack",
]
