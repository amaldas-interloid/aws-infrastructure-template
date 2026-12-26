"""Minimal, versioned, provider-agnostic integration contract."""

from aws_infrastructure_template.contracts.naming import (
    RESERVED_TAG_KEYS,
    ComponentName,
    enabled_components,
    requires_shared_network,
    stack_description,
    stack_id,
    standard_tags,
)
from aws_infrastructure_template.contracts.outputs import (
    DeploymentManifest,
    StackDescriptor,
    build_manifest,
)
from aws_infrastructure_template.contracts.provider import InfraProvider
from aws_infrastructure_template.contracts.version import (
    CONFIG_SCHEMA_VERSION,
    CONTRACT_VERSION,
    PACKAGE_VERSION,
)

__all__ = [
    "CONFIG_SCHEMA_VERSION",
    "CONTRACT_VERSION",
    "PACKAGE_VERSION",
    "RESERVED_TAG_KEYS",
    "ComponentName",
    "DeploymentManifest",
    "InfraProvider",
    "StackDescriptor",
    "build_manifest",
    "enabled_components",
    "requires_shared_network",
    "stack_description",
    "stack_id",
    "standard_tags",
]
