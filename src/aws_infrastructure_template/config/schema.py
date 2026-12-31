from __future__ import annotations

import ipaddress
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
DatabaseProviderName = Literal["rds", "external"]
DatabaseEngine = Literal["postgres", "mysql"]
DatabaseStorageType = Literal["gp2", "gp3", "io1", "io2"]

_DEFAULT_DB_PORTS: dict[DatabaseEngine, int] = {
    "postgres": 5432,
    "mysql": 3306,
}
_RDS_STORAGE_MIN_GIB: dict[DatabaseStorageType, int] = {
    "gp2": 20,
    "gp3": 20,
    "io1": 100,
    "io2": 100,
}
_RDS_STORAGE_MAX_GIB = 65_536

_ACCOUNT_ID_RE = re.compile(r"^\d{12}$")
_AWS_REGION_RE = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d+$")
_AWS_AZ_RE = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d+[a-z]$")
_PROJECT_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}[a-z0-9]$")
_DOMAIN_RE = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_RDS_INSTANCE_CLASS_RE = re.compile(r"^db\.[a-z][a-z0-9-]*\.[a-z0-9]+$")
_POSTGRES_DB_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,62}$")
_MYSQL_DB_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,63}$")
_TAG_KEY_RE = re.compile(r"^[A-Za-z0-9 _.:/=+\-@]{1,128}$")
_GITHUB_OIDC_PROVIDER_ARN_RE = re.compile(
    r"^arn:aws[a-z-]*:iam::\d{12}:oidc-provider/token\.actions\.githubusercontent\.com$"
)
_GITHUB_REPOSITORY_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9_.-]{1,100}$"
)
_GITHUB_NUMERIC_ID_RE = re.compile(r"^\d+$")
_FORBIDDEN_GITHUB_SUBJECT_CHARS_RE = re.compile(r"[\s*:?]")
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
    """Target AWS account and region overrides (defaults resolve from CDK environment)."""

    account_id: str | None = Field(
        default=None,
        description=(
            "Optional explicit 12-digit AWS account ID override. "
            "When omitted, resolved from CDK_DEFAULT_ACCOUNT."
        ),
    )
    region: str | None = Field(
        default=None,
        description=(
            "Optional explicit AWS region override (for example, us-east-1). "
            "When omitted, resolved from CDK_DEFAULT_REGION."
        ),
    )

    @field_validator("account_id")
    @classmethod
    def _validate_account_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _ACCOUNT_ID_RE.match(value):
            raise ValueError("account_id must be a 12-digit numeric string.")
        return value

    @field_validator("region")
    @classmethod
    def _validate_region(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _AWS_REGION_RE.match(value):
            raise ValueError(f"Invalid AWS region format: {value!r}.")
        return value


class NetworkConfig(_StrictModel):
    """Shared VPC networking configuration."""

    cidr: str = Field(
        default="10.0.0.0/16",
        description="IPv4 CIDR block for the shared VPC (prefix /16 to /28).",
    )
    max_azs: int = Field(
        default=2,
        ge=1,
        le=6,
        description="Maximum number of availability zones when availability_zones is omitted.",
    )
    availability_zones: list[Annotated[str, Field(min_length=1)]] | None = Field(
        default=None,
        min_length=1,
        description=(
            "Optional explicit AWS availability zone names (for example, "
            "['us-east-1a', 'us-east-1b']). Overrides max_azs when provided."
        ),
    )
    public_subnet_cidr_mask: int = Field(default=24, ge=16, le=28)
    private_subnet_cidr_mask: int = Field(default=24, ge=16, le=28)
    isolated_subnet_cidr_mask: int = Field(default=24, ge=16, le=28)
    nat_gateways: int = Field(default=1, ge=0, le=6)

    @field_validator("cidr")
    @classmethod
    def _validate_cidr(cls, value: str) -> str:
        try:
            network = ipaddress.IPv4Network(value, strict=True)
        except ValueError as exc:
            raise ValueError(f"Invalid IPv4 VPC CIDR block: {value!r}.") from exc
        if not (16 <= network.prefixlen <= 28):
            raise ValueError(
                f"VPC CIDR prefix length must be between /16 and /28; got /{network.prefixlen}."
            )
        return str(network)

    @field_validator("availability_zones")
    @classmethod
    def _validate_availability_zones(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        seen: set[str] = set()
        for az in value:
            if not _AWS_AZ_RE.match(az):
                raise ValueError(f"Invalid AWS availability zone name: {az!r}.")
            if az in seen:
                raise ValueError(f"Duplicate availability zone in availability_zones: {az!r}.")
            seen.add(az)
        return value

    @model_validator(mode="after")
    def _validate_network_capacity(self) -> NetworkConfig:
        az_count = (
            len(self.availability_zones) if self.availability_zones is not None else self.max_azs
        )
        if self.nat_gateways > az_count:
            raise ValueError(
                f"network.nat_gateways ({self.nat_gateways}) cannot exceed "
                f"the configured availability zone count ({az_count})."
            )

        vpc_network = ipaddress.IPv4Network(self.cidr, strict=True)
        masks = (
            ("public_subnet_cidr_mask", self.public_subnet_cidr_mask),
            ("private_subnet_cidr_mask", self.private_subnet_cidr_mask),
            ("isolated_subnet_cidr_mask", self.isolated_subnet_cidr_mask),
        )
        required_addresses = 0
        for field_name, mask in masks:
            if mask <= vpc_network.prefixlen:
                raise ValueError(
                    f"network.{field_name} (/{mask}) must be larger than the VPC "
                    f"CIDR prefix (/{vpc_network.prefixlen})."
                )
            required_addresses += az_count * (2 ** (32 - mask))

        if required_addresses > vpc_network.num_addresses:
            raise ValueError(
                f"VPC CIDR {self.cidr} ({vpc_network.num_addresses} addresses) cannot fit "
                f"{az_count} AZ(s) x 3 subnet tiers ({required_addresses} addresses required)."
            )
        return self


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
    provider: DatabaseProviderName = "rds"
    database_host: str | None = None
    engine: DatabaseEngine = "postgres"
    engine_version: str = Field(default="16", min_length=1, max_length=20)
    instance_class: str = Field(default="db.t4g.micro", min_length=1, max_length=64)
    allocated_storage_gib: int = Field(default=20, ge=20, le=_RDS_STORAGE_MAX_GIB)
    max_allocated_storage_gib: int | None = Field(default=100, ge=20, le=_RDS_STORAGE_MAX_GIB)
    storage_type: DatabaseStorageType = "gp3"
    database_name: str = Field(default="appdb", min_length=1, max_length=64)
    port: int = Field(
        default=5432,
        ge=1,
        le=65535,
        description=(
            "Database listener port. Defaults to 5432 for postgres and 3306 for mysql when omitted."
        ),
    )
    backup_retention_days: int = Field(default=1, ge=0, le=35)
    deletion_protection: bool = False
    encryption_at_rest: bool = True
    multi_az: bool = False
    publicly_accessible: bool = False

    @field_validator("instance_class")
    @classmethod
    def _validate_instance_class(cls, value: str) -> str:
        if not _RDS_INSTANCE_CLASS_RE.match(value):
            raise ValueError(
                f"Invalid RDS instance_class: {value!r}. "
                "Expected format like 'db.t4g.micro' or 'db.r6g.large'."
            )
        return value

    @model_validator(mode="after")
    def _validate_rds_constraints(self) -> DatabaseConfig:
        if "port" not in self.model_fields_set:
            object.__setattr__(self, "port", _DEFAULT_DB_PORTS[self.engine])

        min_storage_gib = _RDS_STORAGE_MIN_GIB[self.storage_type]
        if self.allocated_storage_gib < min_storage_gib:
            raise ValueError(
                f"database.allocated_storage_gib must be >= {min_storage_gib} "
                f"for storage_type {self.storage_type!r}."
            )

        if (
            self.max_allocated_storage_gib is not None
            and self.max_allocated_storage_gib < self.allocated_storage_gib
        ):
            raise ValueError(
                "database.max_allocated_storage_gib must be greater than or equal to "
                "allocated_storage_gib."
            )

        if self.engine == "postgres" and not _POSTGRES_DB_NAME_RE.match(self.database_name):
            raise ValueError(
                f"Invalid PostgreSQL database_name: {self.database_name!r}. "
                "Must be 1-63 characters, start with a letter, and contain only "
                "letters, digits, or underscores."
            )
        if self.engine == "mysql" and not _MYSQL_DB_NAME_RE.match(self.database_name):
            raise ValueError(
                f"Invalid MySQL database_name: {self.database_name!r}. "
                "Must be 1-64 characters, start with a letter, and contain only "
                "alphanumeric characters."
            )
        return self


class EcsConfig(_StrictModel):
    launch_type: EcsLaunchType = "FARGATE"
    enable_load_balancer: bool = True
    create_service: bool = True
    container_port: int = Field(default=8000, ge=1, le=65535)
    desired_count: int = Field(default=1, ge=0)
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

class SecretsConfig(_StrictModel):
    application_secret_arn: str | None = None
    database_secret_arn: str | None = None


class GitHubActionsDeployConfig(_StrictModel):
    """Optional configuration for an application-specific GitHub Actions ECS deployer role."""

    enabled: bool = Field(
        default=False,
        description="Enable creation of the GitHub Actions ECS deployer IAM role in BackendStack.",
    )
    oidc_provider_arn: str | None = Field(
        default=None,
        description=(
            "ARN of the existing account-level IAM OIDC provider for "
            "https://token.actions.githubusercontent.com."
        ),
    )
    repository: str | None = Field(
        default=None,
        description="GitHub repository allowed to assume the role, in 'owner/repository' format.",
    )
    owner_id: str | None = Field(
        default=None,
        description=(
            "Optional immutable numeric GitHub owner ID for immutable OIDC subject claims. "
            "Must be specified together with repository_id."
        ),
    )
    repository_id: str | None = Field(
        default=None,
        description=(
            "Optional immutable numeric GitHub repository ID for immutable OIDC subject claims. "
            "Must be specified together with owner_id."
        ),
    )
    branch: str | None = Field(
        default=None,
        description=(
            "GitHub branch name used as the trusted OIDC subject "
            "(repo:<owner>/<repo>:ref:refs/heads/<branch>). "
            "Mutually exclusive with github_environment."
        ),
    )
    github_environment: str | None = Field(
        default=None,
        description=(
            "GitHub Actions environment name used as the trusted OIDC subject "
            "(repo:<owner>/<repo>:environment:<name>). "
            "Mutually exclusive with branch."
        ),
    )

    @field_validator("oidc_provider_arn")
    @classmethod
    def _validate_oidc_provider_arn(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _GITHUB_OIDC_PROVIDER_ARN_RE.match(value):
            raise ValueError(
                "github_actions.oidc_provider_arn must be an IAM OIDC provider ARN for "
                "'token.actions.githubusercontent.com'."
            )
        return value

    @field_validator("repository")
    @classmethod
    def _validate_repository(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _GITHUB_REPOSITORY_RE.match(value):
            raise ValueError(
                "github_actions.repository must be in 'owner/repository' format."
            )
        _, repo_name = value.split("/", maxsplit=1)
        if repo_name in {".", ".."}:
            raise ValueError(
                "github_actions.repository must not use '.' or '..' as the repository name."
            )
        return value

    @field_validator("owner_id")
    @classmethod
    def _validate_owner_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _GITHUB_NUMERIC_ID_RE.match(value):
            raise ValueError("github_actions.owner_id must be a numeric string.")
        return value

    @field_validator("repository_id")
    @classmethod
    def _validate_repository_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _GITHUB_NUMERIC_ID_RE.match(value):
            raise ValueError("github_actions.repository_id must be a numeric string.")
        return value

    @field_validator("branch")
    @classmethod
    def _validate_branch(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value or len(value) > 255:
            raise ValueError("github_actions.branch must be 1-255 characters.")
        if _FORBIDDEN_GITHUB_SUBJECT_CHARS_RE.search(value):
            raise ValueError(
                "github_actions.branch must not contain whitespace, '*', '?', or ':'."
            )
        if value.startswith(("refs/", "/")) or value.endswith("/") or ".." in value:
            raise ValueError(
                "github_actions.branch must be a plain branch name without a 'refs/' prefix, "
                "leading/trailing '/', or '..'."
            )
        return value

    @field_validator("github_environment")
    @classmethod
    def _validate_github_environment(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value or len(value) > 255:
            raise ValueError("github_actions.github_environment must be 1-255 characters.")
        if _FORBIDDEN_GITHUB_SUBJECT_CHARS_RE.search(value):
            raise ValueError(
                "github_actions.github_environment must not contain whitespace, '*', '?', or ':'."
            )
        return value

    @model_validator(mode="after")
    def _validate_github_actions_policy(self) -> GitHubActionsDeployConfig:
        if (self.owner_id is None) != (self.repository_id is None):
            raise ValueError(
                "github_actions.owner_id and github_actions.repository_id must be "
                "specified together."
            )
        if self.branch is not None and self.github_environment is not None:
            raise ValueError(
                "github_actions.branch and github_actions.github_environment are mutually "
                "exclusive; specify only one."
            )
        if self.enabled:
            missing: list[str] = []
            if self.oidc_provider_arn is None:
                missing.append("oidc_provider_arn")
            if self.repository is None:
                missing.append("repository")
            if self.branch is None and self.github_environment is None:
                missing.append("branch or github_environment")
            if missing:
                raise ValueError(
                    "github_actions.enabled=true requires: " + ", ".join(missing) + "."
                )
        return self


class InfrastructureConfig(_StrictModel):

    schema_version: Literal["1.0"] = "1.0"
    project: str = Field(
        description="Lowercase kebab-case project identifier (3-32 characters).",
    )
    environment: EnvironmentName
    iac_provider: IacProviderName = "cdk"
    aws: AwsTargetConfig = Field(default_factory=AwsTargetConfig)
    network: NetworkConfig = Field(default_factory=NetworkConfig)
    frontend: FrontendConfig = Field(default_factory=FrontendConfig)
    backend: BackendConfig = Field(default_factory=BackendConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    secrets: SecretsConfig = Field(default_factory=SecretsConfig)
    deployment: DeploymentConfig = Field(default_factory=DeploymentConfig)
    registry: RegistryConfig = Field(default_factory=RegistryConfig)
    github_actions: GitHubActionsDeployConfig = Field(default_factory=GitHubActionsDeployConfig)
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

        if self.database.enabled and self.database.provider == "rds":
            if self.network.availability_zones is not None:
                if len(set(self.network.availability_zones)) < 2:
                    raise ValueError(
                        "RDS database requires at least 2 unique availability zones in "
                        "network.availability_zones when database.enabled=true."
                    )
            elif self.network.max_azs < 2:
                raise ValueError(
                    "RDS database requires network.max_azs >= 2 when database.enabled=true."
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
