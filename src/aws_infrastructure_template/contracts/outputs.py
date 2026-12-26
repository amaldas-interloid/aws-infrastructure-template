"""Minimal, versioned manifest models consumed by external repositories and CI/CD."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from aws_infrastructure_template.config.loader import resolve_aws_target
from aws_infrastructure_template.config.schema import (
    EnvironmentName,
    IacProviderName,
    InfrastructureConfig,
)
from aws_infrastructure_template.contracts.naming import (
    ALL_COMPONENTS,
    ComponentName,
    requires_shared_network,
    stack_description,
    stack_id,
    standard_tags,
)
from aws_infrastructure_template.contracts.version import (
    CONFIG_SCHEMA_VERSION,
    CONTRACT_VERSION,
)

_PLANNED_OUTPUT_KEYS: dict[ComponentName, tuple[str, ...]] = {
    "network": ("vpc_id",),
    "frontend": ("frontend_url", "distribution_id"),
    "backend": ("backend_url", "service_name"),
    "database": ("database_endpoint", "secret_arn"),
}


class StackDescriptor(BaseModel):
    """Stable description of a single component stack."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    component: ComponentName
    stack_name: str
    enabled: bool
    account_id: str
    region: str
    description: str
    planned_outputs: tuple[str, ...]


class DeploymentManifest(BaseModel):
    """Minimal, versioned integration manifest emitted without AWS API calls."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    contract_version: str = CONTRACT_VERSION
    schema_version: str = CONFIG_SCHEMA_VERSION
    project: str
    environment: EnvironmentName
    iac_provider: IacProviderName
    aws_account_id: str
    aws_region: str
    stacks: tuple[StackDescriptor, ...]
    tags: dict[str, str]


def build_manifest(config: InfrastructureConfig) -> DeploymentManifest:
    """Build the canonical DeploymentManifest from a validated configuration."""
    account_id, region = resolve_aws_target(config.aws, source="DeploymentManifest")
    enabled_map: dict[ComponentName, bool] = {
        "network": requires_shared_network(config),
        "frontend": config.frontend.enabled,
        "backend": config.backend.enabled,
        "database": config.database.enabled,
    }

    descriptors: list[StackDescriptor] = []
    for component in ALL_COMPONENTS:
        is_enabled = enabled_map[component]

        planned_outputs = _PLANNED_OUTPUT_KEYS[component] if is_enabled else ()

        descriptor = StackDescriptor(
            component=component,
            stack_name=stack_id(config.project, config.environment, component),
            enabled=is_enabled,
            account_id=account_id,
            region=region,
            description=stack_description(
                config.project,
                config.environment,
                component,
                config.iac_provider,
            ),
            planned_outputs=planned_outputs,
        )
        descriptors.append(descriptor)

    return DeploymentManifest(
        project=config.project,
        environment=config.environment,
        iac_provider=config.iac_provider,
        aws_account_id=account_id,
        aws_region=region,
        stacks=tuple(descriptors),
        tags=standard_tags(config),
    )
