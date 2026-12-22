"""Reusable frontend hosting construct boundary (zero AWS resources in scaffold phase)."""

from __future__ import annotations

from constructs import Construct

from aws_infrastructure_template.config.schema import EnvironmentName, FrontendConfig


class FrontendConstruct(Construct):
    """Config-driven frontend scaffold.

    No billable AWS resources (such as S3 or CloudFront) are synthesized in this phase.
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        config: FrontendConfig,
        environment: EnvironmentName,
    ) -> None:
        super().__init__(scope, construct_id)
        self.config = config
        self.environment = environment
        self.component_name = "frontend"

        self.node.add_metadata(
            "scaffold_intent",
            {
                "component": self.component_name,
                "environment": environment,
                "framework": config.framework,
                "https_only": config.https_only,
                "custom_domain": config.custom_domain,
                "spa_routing": config.spa_routing,
                "resources_created": 0,
            },
        )
