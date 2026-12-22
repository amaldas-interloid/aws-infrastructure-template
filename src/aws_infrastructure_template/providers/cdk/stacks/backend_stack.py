"""Independently testable backend scaffold stack."""

from __future__ import annotations

from constructs import Construct

from aws_infrastructure_template.config.schema import InfrastructureConfig
from aws_infrastructure_template.providers.cdk.constructs.backend import BackendConstruct
from aws_infrastructure_template.providers.cdk.stacks.base import BaseInfraStack


class BackendStack(BaseInfraStack):
    """Stack wrapping BackendConstruct (zero AWS resources in scaffold phase)."""

    def __init__(self, scope: Construct, *, config: InfrastructureConfig) -> None:
        super().__init__(scope, config=config, component="backend")
        self.backend = BackendConstruct(
            self,
            "Backend",
            config=config.backend,
            environment=config.environment,
        )
