"""CDK application builder wiring validated configuration to enabled stacks."""

from __future__ import annotations

import aws_cdk as cdk

from aws_infrastructure_template.config.schema import InfrastructureConfig
from aws_infrastructure_template.contracts.naming import requires_shared_network
from aws_infrastructure_template.providers.cdk.provider import validate_cdk_config
from aws_infrastructure_template.providers.cdk.stacks import (
    BackendStack,
    DatabaseStack,
    FrontendStack,
    NetworkStack,
)


def build_app(
    config: InfrastructureConfig,
    *,
    app: cdk.App | None = None,
    outdir: str | None = None,
) -> cdk.App:
    validate_cdk_config(config)

    cdk_app = cdk.App(outdir=outdir) if app is None else app

    network_stack: NetworkStack | None = None
    if requires_shared_network(config):
        network_stack = NetworkStack(cdk_app, config=config)

    if config.frontend.enabled:
        FrontendStack(cdk_app, config=config)

    database_stack: DatabaseStack | None = None

    if config.database.enabled and config.database.provider == "rds":
        database_vpc = network_stack.vpc if network_stack is not None else None
        database_backend_sg = (
            network_stack.backend_security_group if network_stack is not None else None
        )
        database_stack = DatabaseStack(
            cdk_app,
            config=config,
            vpc=database_vpc,
            backend_security_group=database_backend_sg,
        )
        if network_stack is not None and database_vpc is not None:
            database_stack.add_dependency(network_stack)

    if config.backend.enabled:
        backend_vpc = (
            network_stack.vpc
            if network_stack is not None and config.deployment.provider == "ecs"
            else None
        )
        backend_sg = (
            network_stack.backend_security_group
            if network_stack is not None and config.deployment.provider == "ecs"
            else None
        )
        backend_stack = BackendStack(
            cdk_app,
            config=config,
            vpc=backend_vpc,
            backend_security_group=backend_sg,
            database_endpoint=(
                database_stack.database_endpoint
                if database_stack is not None
                else None
            ),
            database_secret=(
                database_stack.secret
                if database_stack is not None
                else None
            ),
        )
        if network_stack is not None and backend_vpc is not None:
            backend_stack.add_dependency(network_stack)

        if database_stack is not None:
            backend_stack.add_dependency(database_stack)

    return cdk_app
