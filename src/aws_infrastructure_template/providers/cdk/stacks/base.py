"""Shared base stack applying environment bindings, tags, metadata, and safety settings."""

from __future__ import annotations

import aws_cdk as cdk
from constructs import Construct

from aws_infrastructure_template.config.loader import resolve_aws_target
from aws_infrastructure_template.config.schema import AwsTargetConfig, InfrastructureConfig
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
        account_id, region = resolve_aws_target(config.aws, source=f"stack {full_stack_id}")
        resolved_config = (
            config
            if config.aws.account_id == account_id and config.aws.region == region
            else config.model_copy(
                update={"aws": AwsTargetConfig(account_id=account_id, region=region)}
            )
        )
        tags = standard_tags(resolved_config)
        super().__init__(
            scope,
            full_stack_id,
            env=cdk.Environment(
                account=account_id,
                region=region,
            ),
            description=stack_description(
                resolved_config.project,
                resolved_config.environment,
                component,
                resolved_config.iac_provider,
            ),
            tags=tags,
            termination_protection=(resolved_config.environment == "production"),
            synthesizer=cdk.DefaultStackSynthesizer(generate_bootstrap_version_rule=False),
        )
        self.config = resolved_config
        self.component = component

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
