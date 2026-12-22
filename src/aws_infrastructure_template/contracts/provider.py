"""Provider protocol allowing CDK and future Terraform implementations to stay isolated."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from aws_infrastructure_template.config.schema import InfrastructureConfig
from aws_infrastructure_template.contracts.outputs import DeploymentManifest


@runtime_checkable
class InfraProvider(Protocol):
    """Minimal contract implemented by each IaC provider backend."""

    @property
    def name(self) -> str:
        """Short provider identifier (for example, 'cdk' or 'terraform')."""
        ...

    def validate(self, config: InfrastructureConfig) -> None:
        """Perform provider-specific validation without accessing AWS."""
        ...

    def describe(self, config: InfrastructureConfig) -> DeploymentManifest:
        """Return the stable deployment manifest for the given configuration."""
        ...
