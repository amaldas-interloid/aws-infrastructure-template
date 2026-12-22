"""Independently testable frontend scaffold stack."""

from __future__ import annotations

from constructs import Construct

from aws_infrastructure_template.config.schema import InfrastructureConfig
from aws_infrastructure_template.providers.cdk.constructs.frontend import FrontendConstruct
from aws_infrastructure_template.providers.cdk.stacks.base import BaseInfraStack


class FrontendStack(BaseInfraStack):
    """Stack wrapping FrontendConstruct (zero AWS resources in scaffold phase)."""

    def __init__(self, scope: Construct, *, config: InfrastructureConfig) -> None:
        super().__init__(scope, config=config, component="frontend")
        self.frontend = FrontendConstruct(
            self,
            "Frontend",
            config=config.frontend,
            environment=config.environment,
        )
