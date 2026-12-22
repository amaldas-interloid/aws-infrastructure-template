"""CDK provider adapter implementing the shared InfraProvider protocol."""

from __future__ import annotations

from aws_infrastructure_template.config.schema import InfrastructureConfig
from aws_infrastructure_template.contracts.outputs import DeploymentManifest, build_manifest


def validate_cdk_config(config: InfrastructureConfig) -> None:
    """Ensure the configuration targets the CDK provider."""
    if config.iac_provider != "cdk":
        raise ValueError(
            f"CdkProvider cannot handle iac_provider={config.iac_provider!r}; expected 'cdk'."
        )


class CdkProvider:
    """AWS CDK implementation of InfraProvider."""

    @property
    def name(self) -> str:
        return "cdk"

    def validate(self, config: InfrastructureConfig) -> None:
        validate_cdk_config(config)

    def describe(self, config: InfrastructureConfig) -> DeploymentManifest:
        self.validate(config)
        return build_manifest(config)
