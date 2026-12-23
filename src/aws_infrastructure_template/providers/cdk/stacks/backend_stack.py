from __future__ import annotations

from constructs import Construct

from aws_infrastructure_template.config.schema import InfrastructureConfig
from aws_infrastructure_template.providers.cdk.constructs.backend import BackendConstruct
from aws_infrastructure_template.providers.cdk.constructs.ecr import EcrRepositoryConstruct
from aws_infrastructure_template.providers.cdk.constructs.ecs import EcsClusterConstruct
from aws_infrastructure_template.providers.cdk.constructs.vpc import VpcConstruct
from aws_infrastructure_template.providers.cdk.stacks.base import BaseInfraStack


class BackendStack(BaseInfraStack):
    def __init__(self, scope: Construct, *, config: InfrastructureConfig) -> None:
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

        self.vpc: VpcConstruct | None
        self.ecs: EcsClusterConstruct | None
        if config.deployment.provider == "ecs":
            self.vpc = VpcConstruct(self, "Vpc")
            self.ecs = EcsClusterConstruct(self, "EcsCluster")
        else:
            self.vpc = None
            self.ecs = None
