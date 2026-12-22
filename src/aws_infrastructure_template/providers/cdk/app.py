"""CDK application builder wiring validated configuration to enabled stacks."""

from __future__ import annotations

import aws_cdk as cdk

from aws_infrastructure_template.config.schema import InfrastructureConfig
from aws_infrastructure_template.providers.cdk.provider import validate_cdk_config
from aws_infrastructure_template.providers.cdk.stacks import (
    BackendStack,
    DatabaseStack,
    FrontendStack,
)


def build_app(
    config: InfrastructureConfig,
    *,
    app: cdk.App | None = None,
    outdir: str | None = None,
) -> cdk.App:
    """Build a CDK App containing stacks for all enabled components.

    Raises ValueError if config.iac_provider is not 'cdk'.
    No AWS API calls or billable AWS resources are created.
    """
    validate_cdk_config(config)

    if app is None:
        cdk_app = cdk.App(outdir=outdir)
    else:
        cdk_app = app

    if config.frontend.enabled:
        FrontendStack(cdk_app, config=config)

    if config.backend.enabled:
        BackendStack(cdk_app, config=config)

    if config.database.enabled:
        DatabaseStack(cdk_app, config=config)

    return cdk_app
