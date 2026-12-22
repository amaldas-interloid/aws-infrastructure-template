"""Shared base stack applying environment bindings, tags, metadata, and safety settings."""

from __future__ import annotations

import aws_cdk as cdk
from constructs import Construct

from aws_infrastructure_template.config.schema import InfrastructureConfig
from aws_infrastructure_template.contracts.naming import (
    ComponentName,
    stack_description,
    stack_id,
    standard_tags,
)
from aws_infrastructure_template.contracts.version import (
    CONFIG_SCHEMA_VERSION,
    CONTRACT_VERSION,
)


class BaseInfraStack(cdk.Stack):
    """Base stack for all component stacks in aws-infrastructure-template."""

    def __init__(
        self,
        scope: Construct,
        *,
        config: InfrastructureConfig,
        component: ComponentName,
    ) -> None:
        full_stack_id = stack_id(config.project, config.environment, component)
        tags = standard_tags(config)
        super().__init__(
            scope,
            full_stack_id,
            env=cdk.Environment(
                account=config.aws.account_id,
                region=config.aws.region,
            ),
            description=stack_description(
                config.project,
                config.environment,
                component,
                config.iac_provider,
            ),
            tags=tags,
            termination_protection=(config.environment == "production"),
            synthesizer=cdk.DefaultStackSynthesizer(generate_bootstrap_version_rule=False),
        )
        self.config = config
        self.component = component

        for key, value in tags.items():
            cdk.Tags.of(self).add(key, value)

        self.template_options.metadata = {
            "aws-infrastructure-template": {
                "contract_version": CONTRACT_VERSION,
                "schema_version": CONFIG_SCHEMA_VERSION,
                "project": config.project,
                "environment": config.environment,
                "component": component,
                "iac_provider": config.iac_provider,
                "phase": "scaffold-zero-resources",
            }
        }
