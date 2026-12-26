"""Shared VPC network stack owning public, private-with-egress, and isolated subnets."""

from __future__ import annotations

from constructs import Construct

from aws_infrastructure_template.config.schema import InfrastructureConfig
from aws_infrastructure_template.providers.cdk.constructs.vpc import VpcConstruct
from aws_infrastructure_template.providers.cdk.stacks.base import BaseInfraStack


class NetworkStack(BaseInfraStack):
    """Stack owning the shared VPC consumed by backend and database stacks."""

    def __init__(self, scope: Construct, *, config: InfrastructureConfig) -> None:
        super().__init__(scope, config=config, component="network")
        self.vpc_construct = VpcConstruct(self, "Vpc", config=config.network)
        self.vpc = self.vpc_construct.vpc
