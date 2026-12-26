from __future__ import annotations

import aws_cdk as cdk
from aws_cdk import aws_ec2 as ec2
from constructs import Construct

from aws_infrastructure_template.config.schema import InfrastructureConfig
from aws_infrastructure_template.providers.cdk.constructs.alb import AlbConstruct
from aws_infrastructure_template.providers.cdk.constructs.backend import BackendConstruct
from aws_infrastructure_template.providers.cdk.constructs.ecr import EcrRepositoryConstruct
from aws_infrastructure_template.providers.cdk.constructs.ecs import EcsClusterConstruct
from aws_infrastructure_template.providers.cdk.constructs.ecs_service import (
    EcsFargateServiceConstruct,
)
from aws_infrastructure_template.providers.cdk.constructs.ecs_task_definition import (
    EcsFargateTaskDefinitionConstruct,
)
from aws_infrastructure_template.providers.cdk.stacks.base import BaseInfraStack


class BackendStack(BaseInfraStack):
    def __init__(
        self,
        scope: Construct,
        *,
        config: InfrastructureConfig,
        vpc: ec2.IVpc | None = None,
    ) -> None:
        super().__init__(scope, config=config, component="backend")
        self.backend = BackendConstruct(
            self,
            "Backend",
            config=config.backend,
            environment=config.environment,
        )
        self.ecr: EcrRepositoryConstruct | None
        if config.registry.provider == "ecr":
            self.ecr = EcrRepositoryConstruct(
                self,
                "EcrRepository",
                config=config.registry.ecr,
            )
        else:
            self.ecr = None

        self.vpc: ec2.IVpc | None
        self.ecs: EcsClusterConstruct | None
        self.alb: AlbConstruct | None
        self.image_tag_parameter: cdk.CfnParameter | None
        self.task_definition: EcsFargateTaskDefinitionConstruct | None
        self.service: EcsFargateServiceConstruct | None
        if config.deployment.provider == "ecs":
            if vpc is None:
                raise ValueError(
                    "BackendStack requires a shared vpc when deployment.provider is 'ecs'."
                )
            self.vpc = vpc
            self.ecs = EcsClusterConstruct(self, "EcsCluster", vpc=self.vpc)
            if config.deployment.ecs.enable_load_balancer is True:
                self.alb = AlbConstruct(
                    self,
                    "Alb",
                    vpc=self.vpc,
                    target_port=config.deployment.ecs.container_port,
                    health_check_path=config.backend.health_check_path,
                )
            else:
                self.alb = None

            if (
                config.deployment.ecs.launch_type == "FARGATE"
                and config.registry.provider == "ecr"
                and self.ecr is not None
            ):
                self.image_tag_parameter = cdk.CfnParameter(
                    self,
                    "BackendImageTag",
                    type="String",
                    description="Immutable ECR image tag to deploy, such as a Git commit SHA.",
                )
                self.task_definition = EcsFargateTaskDefinitionConstruct(
                    self,
                    "TaskDefinition",
                    ecr_repository=self.ecr.repository,
                    image_tag=self.image_tag_parameter.value_as_string,
                    container_port=config.deployment.ecs.container_port,
                    health_check_path=config.backend.health_check_path,
                    health_check_command=config.backend.health_check_command,
                    health_check_interval=config.backend.health_check_interval,
                    health_check_timeout=config.backend.health_check_timeout,
                    health_check_retries=config.backend.health_check_retries,
                    health_check_start_period=config.backend.health_check_start_period,
                )
                self.service = EcsFargateServiceConstruct(
                    self,
                    "Service",
                    cluster=self.ecs.cluster,
                    task_definition=self.task_definition.task_definition,
                    vpc=self.vpc,
                    container_port=config.deployment.ecs.container_port,
                    alb_security_group=self.alb.security_group if self.alb is not None else None,
                    target_group=self.alb.target_group if self.alb is not None else None,
                    deployment_circuit_breaker_enabled=(
                        config.deployment.ecs.deployment_circuit_breaker_enabled
                    ),
                    deployment_circuit_breaker_rollback=(
                        config.deployment.ecs.deployment_circuit_breaker_rollback
                    ),
                )
            else:
                self.image_tag_parameter = None
                self.task_definition = None
                self.service = None
        else:
            self.vpc = None
            self.ecs = None
            self.alb = None
            self.image_tag_parameter = None
            self.task_definition = None
            self.service = None
