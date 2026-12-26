"""Deterministic naming and standard tag taxonomy shared across IaC providers."""

from __future__ import annotations

from typing import Literal

from aws_infrastructure_template.config.schema import InfrastructureConfig
from aws_infrastructure_template.contracts.version import CONTRACT_VERSION

ComponentName = Literal["network", "frontend", "backend", "database"]
ALL_COMPONENTS: tuple[ComponentName, ...] = ("network", "frontend", "backend", "database")

RESERVED_TAG_KEYS = frozenset(
    {"ManagedBy", "Project", "Environment", "IacProvider", "ContractVersion"}
)


def stack_id(project: str, environment: str, component: ComponentName) -> str:
    """Return the canonical, deterministic stack identifier."""
    return f"{project}-{environment}-{component}"


def stack_description(
    project: str,
    environment: str,
    component: ComponentName,
    iac_provider: str,
) -> str:
    """Return a consistent stack description."""
    return f"{project} ({environment}) {component} scaffold managed by {iac_provider}."


def requires_shared_network(config: InfrastructureConfig) -> bool:
    """Return True when any enabled stack consumes the shared VPC."""
    return (config.backend.enabled and config.deployment.provider == "ecs") or (
        config.database.enabled
    )


def enabled_components(config: InfrastructureConfig) -> tuple[ComponentName, ...]:
    """Return the ordered tuple of enabled infrastructure components."""
    active: list[ComponentName] = []
    if requires_shared_network(config):
        active.append("network")
    if config.frontend.enabled:
        active.append("frontend")
    if config.backend.enabled:
        active.append("backend")
    if config.database.enabled:
        active.append("database")
    return tuple(active)


def standard_tags(config: InfrastructureConfig) -> dict[str, str]:
    """Merge user tags with immutable standard governance tags."""
    merged = dict(sorted(config.tags.items()))
    merged.update(
        {
            "ManagedBy": "aws-infrastructure-template",
            "Project": config.project,
            "Environment": config.environment,
            "IacProvider": config.iac_provider,
            "ContractVersion": CONTRACT_VERSION,
        }
    )
    return merged
