"""Reusable database construct boundary (zero AWS resources in scaffold phase)."""

from __future__ import annotations

from constructs import Construct

from aws_infrastructure_template.config.schema import DatabaseConfig, EnvironmentName


class DatabaseConstruct(Construct):
    """Config-driven database scaffold.

    No billable AWS resources (such as RDS or DynamoDB) are synthesized in this phase.
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        config: DatabaseConfig,
        environment: EnvironmentName,
    ) -> None:
        super().__init__(scope, construct_id)
        self.config = config
        self.environment = environment
        self.component_name = "database"

        self.node.add_metadata(
            "scaffold_intent",
            {
                "component": self.component_name,
                "environment": environment,
                "engine": config.engine,
                "engine_version": config.engine_version,
                "backup_retention_days": config.backup_retention_days,
                "deletion_protection": config.deletion_protection,
                "encryption_at_rest": config.encryption_at_rest,
                "multi_az": config.multi_az,
                "publicly_accessible": config.publicly_accessible,
                "resources_created": 0,
            },
        )
