"""Isolated AWS CDK implementation (zero AWS resources created in this phase)."""

from aws_infrastructure_template.providers.cdk.app import build_app
from aws_infrastructure_template.providers.cdk.provider import CdkProvider

__all__ = ["CdkProvider", "build_app"]
