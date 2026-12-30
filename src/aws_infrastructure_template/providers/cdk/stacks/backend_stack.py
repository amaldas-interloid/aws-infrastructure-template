from __future__ import annotations

import aws_cdk as cdk
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_ecs as ecs
from aws_cdk import aws_secretsmanager as secretsmanager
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
from aws_infrastructure_template.providers.cdk.constructs.github_deployer_role import (
    GitHubActionsEcsDeployerRoleConstruct,
)
from aws_infrastructure_template.providers.cdk.constructs.github_ecr_publisher_role import (
    GitHubActionsEcrPublisherRoleConstruct,
)
from aws_infrastructure_template.providers.cdk.stacks.base import BaseInfraStack


class BackendStack(BaseInfraStack):
    def __init__(
        self,
        scope: Construct,
        *,
        config: InfrastructureConfig,
        vpc: ec2.IVpc | None = None,
        backend_security_group: ec2.ISecurityGroup | None = None,
        database_endpoint: str | None = None,
        database_secret: secretsmanager.ISecret | None = None,
    ) -> None:
        super().__init__(scope, config=config, component="backend")
        self.application_secret: secretsmanager.ISecret | None = None

        if config.secrets.application_secret_arn is not None:
            self.application_secret = secretsmanager.Secret.from_secret_complete_arn(
                self,
                "ApplicationSecret",
                config.secrets.application_secret_arn,
            )

        self.database_secret = database_secret

        if self.database_secret is None and config.secrets.database_secret_arn is not None:
            self.database_secret = secretsmanager.Secret.from_secret_complete_arn(
                self,
                "ExternalDatabaseSecret",
                config.secrets.database_secret_arn,
            )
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
                environment = {
                    "ENVIRONMENT": config.environment,
                    "DEBUG": "false",
                    "DB_HOST": database_endpoint or config.database.database_host or "",
                    "DB_PORT": str(config.database.port),
                    "DB_NAME": config.database.database_name,
                    "DB_SSL": "true",
                }

                secrets: dict[str, ecs.Secret] = {}

                if self.application_secret is not None:
                    secrets["SECRET_KEY"] = ecs.Secret.from_secrets_manager(
                        self.application_secret,
                        field="SECRET_KEY",
                    )

                if self.database_secret is not None:
                    secrets["DB_USER"] = ecs.Secret.from_secrets_manager(
                        self.database_secret,
                        field="username",
                    )
                    secrets["DB_PASSWORD"] = ecs.Secret.from_secrets_manager(
                        self.database_secret,
                        field="password",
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
                    environment=environment,
                    secrets=secrets,
                )
                if config.deployment.ecs.create_service:
                    self.service = EcsFargateServiceConstruct(
                        self,
                        "Service",
                        cluster=self.ecs.cluster,
                        task_definition=self.task_definition.task_definition,
                        vpc=self.vpc,
                        container_port=config.deployment.ecs.container_port,
                        desired_count=config.deployment.ecs.desired_count,
                        security_group=backend_security_group,
                        alb_security_group=(
                            self.alb.security_group if self.alb is not None else None
                        ),
                        target_group=self.alb.target_group if self.alb is not None else None,
                        deployment_circuit_breaker_enabled=(
                            config.deployment.ecs.deployment_circuit_breaker_enabled
                        ),
                        deployment_circuit_breaker_rollback=(
                            config.deployment.ecs.deployment_circuit_breaker_rollback
                        ),
                    )
                else:
                    self.service = None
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

        self.github_deployer_role: GitHubActionsEcsDeployerRoleConstruct | None = None
        if config.github_actions.enabled:
            if self.task_definition is None or self.service is None:
                raise ValueError(
                    "BackendStack requires an ECS Fargate service backed by ECR "
                    "(deployment.provider='ecs', launch_type='FARGATE', registry.provider='ecr', "
                    "create_service=true) when github_actions.enabled is true."
                )
            self.github_deployer_role = GitHubActionsEcsDeployerRoleConstruct(
                self,
                "GitHubActionsDeployerRole",
                config=config.github_actions,
                task_definition=self.task_definition.task_definition,
                service=self.service.service,
            )

        self.github_ecr_publisher_role: GitHubActionsEcrPublisherRoleConstruct | None = None
        if config.github_actions.enabled and self.ecr is not None:
            self.github_ecr_publisher_role = GitHubActionsEcrPublisherRoleConstruct(
                self,
                "GitHubActionsEcrPublisherRole",
                config=config.github_actions,
                repository=self.ecr.repository,
            )

        if self.ecr is not None:
            cdk.CfnOutput(
                self,
                "EcrRepositoryUri",
                value=self.ecr.repository.repository_uri,
                description="URI of the Amazon ECR repository for backend images.",
            )
        if self.ecs is not None:
            cdk.CfnOutput(
                self,
                "EcsClusterName",
                value=self.ecs.cluster.cluster_name,
                description="Name of the Amazon ECS cluster running the backend.",
            )
        if self.task_definition is not None:
            cdk.CfnOutput(
                self,
                "EcsTaskDefinitionFamily",
                value=self.task_definition.task_definition.family,
                description="Family name of the Amazon ECS Fargate task definition.",
            )
        if self.service is not None:
            cdk.CfnOutput(
                self,
                "EcsServiceName",
                value=self.service.service.service_name,
                description="Name of the Amazon ECS Fargate service running the backend.",
            )
        if self.github_deployer_role is not None:
            cdk.CfnOutput(
                self,
                "GitHubDeployerRoleArn",
                value=self.github_deployer_role.role.role_arn,
                description=(
                    "ARN of the IAM role assumed by GitHub Actions to deploy the backend ECS "
                    "service."
                ),
            )
        if self.github_ecr_publisher_role is not None:
            cdk.CfnOutput(
                self,
                "GitHubEcrPublisherRoleArn",
                value=self.github_ecr_publisher_role.role.role_arn,
                description=(
                    "ARN of the IAM role assumed by GitHub Actions to publish images to the "
                    "backend ECR repository."
                ),
            )
