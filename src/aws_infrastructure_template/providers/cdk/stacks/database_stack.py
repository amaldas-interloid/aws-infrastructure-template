"""Stack owning the Amazon RDS PostgreSQL database and generated credentials."""

from __future__ import annotations

import aws_cdk as cdk
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_rds as rds
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

from aws_infrastructure_template.config.schema import InfrastructureConfig
from aws_infrastructure_template.providers.cdk.constructs.database import DatabaseConstruct
from aws_infrastructure_template.providers.cdk.stacks.base import BaseInfraStack


class DatabaseStack(BaseInfraStack):
    """Stack wrapping DatabaseConstruct for Amazon RDS PostgreSQL."""

    def __init__(
        self,
        scope: Construct,
        *,
        config: InfrastructureConfig,
        vpc: ec2.IVpc | None = None,
        backend_security_group: ec2.ISecurityGroup | None = None,
    ) -> None:
        super().__init__(scope, config=config, component="database")
        self.vpc: ec2.IVpc | None = vpc
        self.subnet_selection = ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_ISOLATED)

        self.database: DatabaseConstruct | None
        self.instance: rds.DatabaseInstance | None
        self.secret: secretsmanager.ISecret | None
        self.database_endpoint: str | None

        if config.database.enabled and config.database.provider == "rds":
            if vpc is None:
                raise ValueError(
                    "DatabaseStack requires a shared vpc when database.provider is 'rds'."
                )
            self.database = DatabaseConstruct(
                self,
                "Database",
                config=config.database,
                environment=config.environment,
                vpc=vpc,
                backend_security_group=backend_security_group,
            )
            self.instance = self.database.instance
            self.secret = self.database.secret
            self.database_endpoint = self.instance.db_instance_endpoint_address

            cdk.CfnOutput(
                self,
                "DatabaseEndpoint",
                value=self.database_endpoint,
                description="RDS PostgreSQL database endpoint address.",
            )
            if self.secret is not None:
                cdk.CfnOutput(
                    self,
                    "DatabaseSecretArn",
                    value=self.secret.secret_arn,
                    description="ARN of the generated Secrets Manager database credentials secret.",
                )
        else:
            self.database = None
            self.instance = None
            self.secret = None
            self.database_endpoint = None
