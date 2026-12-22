"""Reusable backend service construct boundary (zero AWS resources in scaffold phase)."""

from __future__ import annotations

from constructs import Construct

from aws_infrastructure_template.config.schema import BackendConfig, EnvironmentName


class BackendConstruct(Construct):
    """Config-driven backend service scaffold.

    No billable AWS resources (such as VPC, ECS, ALB, or Lambda) are synthesized in this phase.
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        config: BackendConfig,
        environment: EnvironmentName,
    ) -> None:
        super().__init__(scope, construct_id)
        self.config = config
        self.environment = environment
        self.component_name = "backend"

        self.node.add_metadata(
            "scaffold_intent",
            {
                "component": self.component_name,
                "environment": environment,
                "runtime": config.runtime,
                "port": config.port,
                "health_check_path": config.health_check_path,
                "https_only": config.https_only,
                "min_capacity": config.min_capacity,
                "max_capacity": config.max_capacity,
                "resources_created": 0,
            },
        )
