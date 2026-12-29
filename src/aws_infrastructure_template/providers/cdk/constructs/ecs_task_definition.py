"""Reusable Amazon ECS Fargate task definition construct."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from aws_cdk import Duration, RemovalPolicy
from aws_cdk import aws_ecr as ecr
from aws_cdk import aws_ecs as ecs
from aws_cdk import aws_iam as iam
from aws_cdk import aws_logs as logs
from constructs import Construct


class EcsFargateTaskDefinitionConstruct(Construct):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        ecr_repository: ecr.IRepository,
        image_tag: str,
        container_port: int,
        cpu: int = 256,
        memory_limit_mib: int = 512,
        health_check_path: str = "/health",
        health_check_command: Sequence[str] | None = None,
        health_check_interval: int = 30,
        health_check_timeout: int = 5,
        health_check_retries: int = 3,
        health_check_start_period: int = 30,
        environment: Mapping[str, str] | None = None,
        secrets: Mapping[str, ecs.Secret] | None = None,
    ) -> None:
        super().__init__(scope, construct_id)

        self.execution_role = iam.Role(
            self,
            "ExecutionRole",
            assumed_by=iam.ServicePrincipal("ecs-tasks.amazonaws.com"),
        )
        ecr_repository.grant_pull(self.execution_role)

        self.log_group = logs.LogGroup(
            self,
            "LogGroup",
            retention=logs.RetentionDays.ONE_MONTH,
            removal_policy=RemovalPolicy.RETAIN,
        )
        self.log_group.grant_write(self.execution_role)

        self.task_definition = ecs.FargateTaskDefinition(
            self,
            "TaskDefinition",
            cpu=cpu,
            memory_limit_mib=memory_limit_mib,
            execution_role=self.execution_role,
        )

        resolved_health_check_command = (
            list(health_check_command)
            if health_check_command is not None
            else [
                "CMD-SHELL",
                (
                    'python -c "import urllib.request; '
                    f"urllib.request.urlopen('http://127.0.0.1:{container_port}"
                    f"{health_check_path}', timeout=3)\" || exit 1"
                ),
            ]
        )

        self.container = self.task_definition.add_container(
            "backend",
            environment=dict(environment or {}),
            secrets=dict(secrets or {}),
            essential=True,
            image=ecs.ContainerImage.from_ecr_repository(ecr_repository, tag=image_tag),
            logging=ecs.LogDrivers.aws_logs(
                stream_prefix="backend",
                log_group=self.log_group,
            ),
            health_check=ecs.HealthCheck(
                command=resolved_health_check_command,
                interval=Duration.seconds(health_check_interval),
                timeout=Duration.seconds(health_check_timeout),
                retries=health_check_retries,
                start_period=Duration.seconds(health_check_start_period),
            ),
        )
        self.container.add_port_mappings(
            ecs.PortMapping(
                container_port=container_port,
                protocol=ecs.Protocol.TCP,
            )
        )
