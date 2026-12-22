"""Independently testable database scaffold stack."""

from __future__ import annotations

from constructs import Construct

from aws_infrastructure_template.config.schema import InfrastructureConfig
from aws_infrastructure_template.providers.cdk.constructs.database import DatabaseConstruct
from aws_infrastructure_template.providers.cdk.stacks.base import BaseInfraStack


class DatabaseStack(BaseInfraStack):
    """Stack wrapping DatabaseConstruct (zero AWS resources in scaffold phase)."""

    def __init__(self, scope: Construct, *, config: InfrastructureConfig) -> None:
        super().__init__(scope, config=config, component="database")
        self.database = DatabaseConstruct(
            self,
            "Database",
            config=config.database,
            environment=config.environment,
        )
