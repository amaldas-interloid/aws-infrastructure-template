"""Shared VPC network stack owning public, private-with-egress, and isolated subnets."""

from __future__ import annotations

from aws_cdk import aws_ec2 as ec2
from constructs import Construct

from aws_infrastructure_template.config.schema import InfrastructureConfig
from aws_infrastructure_template.providers.cdk.constructs.vpc import VpcConstruct
from aws_infrastructure_template.providers.cdk.stacks.base import BaseInfraStack


class NetworkStack(BaseInfraStack):
    """Stack owning the shared VPC and optional backend security group."""

    def __init__(self, scope: Construct, *, config: InfrastructureConfig) -> None:
        super().__init__(scope, config=config, component="network")
        self.vpc_construct = VpcConstruct(self, "Vpc", config=config.network)
        self.vpc = self.vpc_construct.vpc

        self.backend_security_group: ec2.SecurityGroup | None
        if (
            config.backend.enabled
            and config.deployment.provider == "ecs"
            and config.deployment.ecs.launch_type == "FARGATE"
            and config.registry.provider == "ecr"
        ):
            self.backend_security_group = ec2.SecurityGroup(
                self,
                "BackendSecurityGroup",
                vpc=self.vpc,
                description="Security group for the ECS Fargate backend service",
                allow_all_outbound=True,
            )
        else:
            self.backend_security_group = None
