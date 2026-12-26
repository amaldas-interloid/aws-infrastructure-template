"""Independently testable database scaffold stack."""

from __future__ import annotations

from aws_cdk import aws_ec2 as ec2
from constructs import Construct

from aws_infrastructure_template.config.schema import InfrastructureConfig
from aws_infrastructure_template.providers.cdk.constructs.database import DatabaseConstruct
from aws_infrastructure_template.providers.cdk.stacks.base import BaseInfraStack


class DatabaseStack(BaseInfraStack):
    """Stack wrapping DatabaseConstruct (zero AWS resources in scaffold phase)."""

    def __init__(
        self,
        scope: Construct,
        *,
        config: InfrastructureConfig,
        vpc: ec2.IVpc | None = None,
    ) -> None:
        super().__init__(scope, config=config, component="database")
        self.vpc: ec2.IVpc | None = vpc
        self.subnet_selection = ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_ISOLATED)
        self.database = DatabaseConstruct(
            self,
            "Database",
            config=config.database,
            environment=config.environment,
        )
