from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EnvironmentName = Literal["development", "staging", "production"]
IacProviderName = Literal["cdk", "terraform"]
DeploymentProviderName = Literal["ecs", "ec2"]
EcsLaunchType = Literal["FARGATE", "EC2"]
RegistryProviderName = Literal["ecr", "dockerhub"]
EcrImageTagMutability = Literal["IMMUTABLE", "MUTABLE"]
FrontendFramework = Literal["react", "nextjs", "static", "vue"]
BackendRuntime = Literal["fastapi", "python", "container"]
DatabaseEngine = Literal["postgres", "mysql", "dynamodb"]

_ACCOUNT_ID_RE = re.compile(r"^\d{12}$")
_AWS_REGION_RE = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d+$")
_PROJECT_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}[a-z0-9]$")
_DOMAIN_RE = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_TAG_KEY_RE = re.compile(r"^[A-Za-z0-9 _.:/=+\-@]{1,128}$")
_RESERVED_TAG_KEYS = frozenset(
    {"ManagedBy", "Project", "Environment", "IacProvider", "ContractVersion"}
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        str_strip_whitespace=True,
        validate_default=True,
    )


class AwsTargetConfig(_StrictModel):
    """Target AWS account and region metadata (no live AWS access performed)."""

    account_id: str = Field(
        description="12-digit AWS account ID (dummy IDs permitted for local synthesis).",
    )
    region: str = Field(
        description="Target AWS region name (for example, us-east-1).",
    )

    @field_validator("account_id")
    @classmethod
    def _validate_account_id(cls, value: str) -> str:
        if not _ACCOUNT_ID_RE.match(value):
            raise ValueError("account_id must be a 12-digit numeric string.")
        return value

    @field_validator("region")
    @classmethod
    def _validate_region(cls, value: str) -> str:
        if not _AWS_REGION_RE.match(value):
            raise ValueError(f"Invalid AWS region format: {value!r}.")
        return value


class FrontendConfig(_StrictModel):
    enabled: bool = True
    framework: FrontendFramework = "static"
    https_only: bool = True
    custom_domain: str | None = None
    spa_routing: bool = True

    @field_validator("custom_domain")
    @classmethod
    def _validate_custom_domain(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.lower()
        if not _DOMAIN_RE.match(normalized):
            raise ValueError(f"Invalid custom_domain hostname: {value!r}.")
        return normalized


class BackendConfig(_StrictModel):
    enabled: bool = True
    runtime: BackendRuntime = "fastapi"
    port: int = Field(default=8000, ge=1, le=65535)
    health_check_path: str = Field(default="/health", pattern=r"^/[^\s]*$")
    health_check_command: list[Annotated[str, Field(min_length=1)]] | None = Field(
        default=None,
        min_length=1,
    )
    health_check_interval: int = Field(default=30, ge=5, le=300)
    health_check_timeout: int = Field(default=5, ge=2, le=60)
    health_check_retries: int = Field(default=3, ge=1, le=10)
    health_check_start_period: int = Field(default=30, ge=0, le=300)
    https_only: bool = True
    min_capacity: int = Field(default=1, ge=1, le=100)
    max_capacity: int = Field(default=2, ge=1, le=100)

    @model_validator(mode="after")
    def _validate_capacity_range(self) -> BackendConfig:
        if self.max_capacity < self.min_capacity:
            raise ValueError("backend.max_capacity must be greater than or equal to min_capacity.")
        return self


class DatabaseConfig(_StrictModel):
    enabled: bool = True
    engine: DatabaseEngine = "postgres"
    engine_version: str = Field(default="16", min_length=1, max_length=20)
    backup_retention_days: int = Field(default=1, ge=0, le=35)
    deletion_protection: bool = False
    encryption_at_rest: bool = True
    multi_az: bool = False
    publicly_accessible: bool = False


class EcsConfig(_StrictModel):
    launch_type: EcsLaunchType = "FARGATE"
    enable_load_balancer: bool = True
    container_port: int = Field(default=8000, ge=1, le=65535)
    deployment_circuit_breaker_enabled: bool = True
    deployment_circuit_breaker_rollback: bool = True

    @model_validator(mode="after")
    def _validate_deployment_circuit_breaker(self) -> EcsConfig:
        if not self.deployment_circuit_breaker_enabled and self.deployment_circuit_breaker_rollback:
            raise ValueError(
                "deployment.ecs.deployment_circuit_breaker_rollback cannot be true "
                "when deployment_circuit_breaker_enabled is false."
            )
        return self


class DeploymentConfig(_StrictModel):
    provider: DeploymentProviderName = "ecs"
    ecs: EcsConfig = Field(default_factory=EcsConfig)


class EcrConfig(_StrictModel):
    scan_on_push: bool = True
    image_tag_mutability: EcrImageTagMutability = "IMMUTABLE"


class RegistryConfig(_StrictModel):
    provider: RegistryProviderName = "ecr"
    ecr: EcrConfig = Field(default_factory=EcrConfig)


class InfrastructureConfig(_StrictModel):
    """Top-level validated configuration contract for all IaC providers."""

    schema_version: Literal["1.0"] = "1.0"
    project: str = Field(
        description="Lowercase kebab-case project identifier (3-32 characters).",
    )
    environment: EnvironmentName
    iac_provider: IacProviderName = "cdk"
    aws: AwsTargetConfig
    frontend: FrontendConfig = Field(default_factory=FrontendConfig)
    backend: BackendConfig = Field(default_factory=BackendConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    deployment: DeploymentConfig = Field(default_factory=DeploymentConfig)
    registry: RegistryConfig = Field(default_factory=RegistryConfig)
    tags: dict[str, str] = Field(default_factory=dict)

    @field_validator("project")
    @classmethod
    def _validate_project(cls, value: str) -> str:
        if not _PROJECT_NAME_RE.match(value):
            raise ValueError(
                "project must be 3-32 chars of lowercase letters, digits, or hyphens, "
                "starting with a letter and ending with a letter or digit."
            )
        return value

    @field_validator("tags")
    @classmethod
    def _validate_tags(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 20:
            raise ValueError("tags may contain at most 20 custom entries.")
        for key, tag_value in value.items():
            if not _TAG_KEY_RE.match(key):
                raise ValueError(f"Invalid tag key: {key!r}.")
            if key in _RESERVED_TAG_KEYS:
                raise ValueError(f"Tag key {key!r} is reserved and set automatically.")
            if not tag_value or len(tag_value) > 256:
                raise ValueError(f"Tag value for {key!r} must be 1-256 characters.")
        return value

    @model_validator(mode="after")
    def _validate_environment_policies(self) -> InfrastructureConfig:
        if not (self.frontend.enabled or self.backend.enabled or self.database.enabled):
            raise ValueError(
                "At least one component (frontend, backend, or database) must be enabled."
            )

        if self.environment == "production":
            errors: list[str] = []
            if self.frontend.enabled and not self.frontend.https_only:
                errors.append("production frontend must enforce https_only=true.")
            if self.backend.enabled:
                if not self.backend.https_only:
                    errors.append("production backend must enforce https_only=true.")
                if self.backend.min_capacity < 2:
                    errors.append("production backend must set min_capacity >= 2.")
            if self.database.enabled:
                if self.database.publicly_accessible:
                    errors.append("production database must set publicly_accessible=false.")
                if not self.database.encryption_at_rest:
                    errors.append("production database must set encryption_at_rest=true.")
                if not self.database.deletion_protection:
                    errors.append("production database must set deletion_protection=true.")
                if not self.database.multi_az:
                    errors.append("production database must set multi_az=true.")
                if self.database.backup_retention_days < 7:
                    errors.append("production database must set backup_retention_days >= 7.")
            if errors:
                raise ValueError("; ".join(errors))

        return self
