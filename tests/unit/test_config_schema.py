"""Unit tests for strict configuration schema validation and production guardrails."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from aws_infrastructure_template.config import InfrastructureConfig
from tests.conftest import make_config_dict


def test_valid_configurations_parse_and_are_immutable() -> None:
    config = InfrastructureConfig.model_validate(make_config_dict(environment="production"))
    assert config.environment == "production"
    assert config.iac_provider == "cdk"
    assert config.database.multi_az is True

    with pytest.raises(ValidationError):
        config.project = "other-app"  # type: ignore[misc]


def test_unknown_top_level_and_nested_fields_are_rejected() -> None:
    data = make_config_dict(overrides={"unexpected": True})
    with pytest.raises(ValidationError, match=r"extra_forbidden|Extra inputs"):
        InfrastructureConfig.model_validate(data)

    nested = make_config_dict(overrides={"backend": {"unknown_key": 123}})
    with pytest.raises(ValidationError, match=r"extra_forbidden|Extra inputs"):
        InfrastructureConfig.model_validate(nested)


def test_unsupported_schema_version_is_rejected() -> None:
    data = make_config_dict(overrides={"schema_version": "2.0"})
    with pytest.raises(ValidationError):
        InfrastructureConfig.model_validate(data)


def test_aws_target_fields_are_optional_in_schema() -> None:
    data = make_config_dict()
    data.pop("aws")
    config = InfrastructureConfig.model_validate(data)
    assert config.aws.account_id is None
    assert config.aws.region is None

    null_fields = make_config_dict()
    null_fields["aws"] = {"account_id": None, "region": None}
    config_null = InfrastructureConfig.model_validate(null_fields)
    assert config_null.aws.account_id is None
    assert config_null.aws.region is None

    partial = make_config_dict()
    partial["aws"] = {"region": "eu-west-1"}
    config_partial = InfrastructureConfig.model_validate(partial)
    assert config_partial.aws.account_id is None
    assert config_partial.aws.region == "eu-west-1"


@pytest.mark.parametrize("bad_account", ["12345", "12345678901a", "1234567890123", ""])
def test_invalid_account_id_is_rejected(bad_account: str) -> None:
    data = make_config_dict(account_id=bad_account)
    with pytest.raises(ValidationError, match="account_id"):
        InfrastructureConfig.model_validate(data)


@pytest.mark.parametrize("bad_region", ["us_east_1", "US-EAST-1", "invalid", ""])
def test_invalid_region_is_rejected(bad_region: str) -> None:
    data = make_config_dict(region=bad_region)
    with pytest.raises(ValidationError, match="Invalid AWS region"):
        InfrastructureConfig.model_validate(data)


@pytest.mark.parametrize("bad_project", ["A", "MyApp", "app_name", "-app", "app-", "a" * 40])
def test_invalid_project_name_is_rejected(bad_project: str) -> None:
    data = make_config_dict(overrides={"project": bad_project})
    with pytest.raises(ValidationError, match="project"):
        InfrastructureConfig.model_validate(data)


def test_invalid_custom_domain_is_rejected() -> None:
    data = make_config_dict(overrides={"frontend": {"custom_domain": "https://bad.example.com"}})
    with pytest.raises(ValidationError, match="custom_domain"):
        InfrastructureConfig.model_validate(data)


def test_valid_custom_domain_is_lowercased() -> None:
    data = make_config_dict(overrides={"frontend": {"custom_domain": "App.Example.Invalid"}})
    config = InfrastructureConfig.model_validate(data)
    assert config.frontend.custom_domain == "app.example.invalid"


def test_backend_max_capacity_must_be_ge_min_capacity() -> None:
    data = make_config_dict(overrides={"backend": {"min_capacity": 4, "max_capacity": 2}})
    with pytest.raises(ValidationError, match="max_capacity"):
        InfrastructureConfig.model_validate(data)


def test_reserved_and_excess_tags_are_rejected() -> None:
    reserved = make_config_dict(overrides={"tags": {"Environment": "custom"}})
    with pytest.raises(ValidationError, match="reserved"):
        InfrastructureConfig.model_validate(reserved)

    too_many = make_config_dict(overrides={"tags": {f"Tag{i}": "val" for i in range(21)}})
    with pytest.raises(ValidationError, match="at most 20"):
        InfrastructureConfig.model_validate(too_many)

    empty_val = make_config_dict(overrides={"tags": {"Team": ""}})
    with pytest.raises(ValidationError, match="1-256"):
        InfrastructureConfig.model_validate(empty_val)


def test_at_least_one_component_must_be_enabled() -> None:
    data = make_config_dict(
        overrides={
            "frontend": {"enabled": False},
            "backend": {"enabled": False},
            "database": {"enabled": False},
        }
    )
    with pytest.raises(ValidationError, match="At least one component"):
        InfrastructureConfig.model_validate(data)


@pytest.mark.parametrize(
    ("overrides", "expected_message"),
    [
        ({"frontend": {"https_only": False}}, "production frontend must enforce https_only=true"),
        ({"backend": {"https_only": False}}, "production backend must enforce https_only=true"),
        ({"backend": {"min_capacity": 1}}, "production backend must set min_capacity >= 2"),
        (
            {"database": {"publicly_accessible": True}},
            "production database must set publicly_accessible=false",
        ),
        (
            {"database": {"encryption_at_rest": False}},
            "production database must set encryption_at_rest=true",
        ),
        (
            {"database": {"deletion_protection": False}},
            "production database must set deletion_protection=true",
        ),
        ({"database": {"multi_az": False}}, "production database must set multi_az=true"),
        (
            {"database": {"backup_retention_days": 3}},
            "production database must set backup_retention_days >= 7",
        ),
    ],
)
def test_production_guardrails_reject_unsafe_settings(
    overrides: dict[str, object],
    expected_message: str,
) -> None:
    data = make_config_dict(
        environment="production",
        account_id="333333333333",
        overrides=overrides,
    )
    with pytest.raises(ValidationError, match=expected_message):
        InfrastructureConfig.model_validate(data)


def test_disabled_database_does_not_trigger_db_production_guardrails() -> None:
    data = make_config_dict(
        environment="production",
        account_id="333333333333",
        overrides={
            "database": {
                "enabled": False,
                "multi_az": False,
                "deletion_protection": False,
                "backup_retention_days": 0,
            }
        },
    )
    config = InfrastructureConfig.model_validate(data)
    assert config.database.enabled is False


def test_terraform_provider_name_is_accepted_by_schema() -> None:
    data = make_config_dict(overrides={"iac_provider": "terraform"})
    config = InfrastructureConfig.model_validate(data)
    assert config.iac_provider == "terraform"


def test_deployment_defaults_to_ecs_fargate_with_load_balancer() -> None:
    config = InfrastructureConfig.model_validate(make_config_dict())
    assert config.deployment.provider == "ecs"
    assert config.deployment.ecs.launch_type == "FARGATE"
    assert config.deployment.ecs.enable_load_balancer is True
    assert config.deployment.ecs.container_port == 8000

    with pytest.raises(ValidationError):
        config.deployment.provider = "ec2"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        config.deployment.ecs.launch_type = "EC2"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        config.deployment.ecs.container_port = 8080  # type: ignore[misc]


def test_ecs_deployment_configuration_overrides() -> None:
    data = make_config_dict(
        overrides={
            "deployment": {
                "provider": "ecs",
                "ecs": {
                    "launch_type": "EC2",
                    "enable_load_balancer": False,
                    "container_port": 8080,
                },
            }
        }
    )
    config = InfrastructureConfig.model_validate(data)
    assert config.deployment.provider == "ecs"
    assert config.deployment.ecs.launch_type == "EC2"
    assert config.deployment.ecs.enable_load_balancer is False
    assert config.deployment.ecs.container_port == 8080


@pytest.mark.parametrize("bad_port", [0, 65536])
def test_invalid_ecs_container_port_is_rejected(bad_port: int) -> None:
    data = make_config_dict(overrides={"deployment": {"ecs": {"container_port": bad_port}}})
    with pytest.raises(ValidationError):
        InfrastructureConfig.model_validate(data)


@pytest.mark.parametrize("iac_provider", ["cdk", "terraform"])
def test_ec2_deployment_provider_is_independent_of_iac_provider(iac_provider: str) -> None:
    data = make_config_dict(
        overrides={
            "iac_provider": iac_provider,
            "deployment": {"provider": "ec2"},
        }
    )
    config = InfrastructureConfig.model_validate(data)
    assert config.iac_provider == iac_provider
    assert config.deployment.provider == "ec2"


@pytest.mark.parametrize("bad_provider", ["lambda", "eks", "ECS", ""])
def test_invalid_deployment_provider_is_rejected(bad_provider: str) -> None:
    data = make_config_dict(overrides={"deployment": {"provider": bad_provider}})
    with pytest.raises(ValidationError):
        InfrastructureConfig.model_validate(data)


@pytest.mark.parametrize("bad_launch_type", ["fargate", "ec2", "SERVERLESS", ""])
def test_invalid_ecs_launch_type_is_rejected(bad_launch_type: str) -> None:
    data = make_config_dict(overrides={"deployment": {"ecs": {"launch_type": bad_launch_type}}})
    with pytest.raises(ValidationError):
        InfrastructureConfig.model_validate(data)


def test_unknown_deployment_and_ecs_fields_are_rejected() -> None:
    with pytest.raises(ValidationError, match=r"extra_forbidden|Extra inputs"):
        InfrastructureConfig.model_validate(
            make_config_dict(overrides={"deployment": {"unknown_field": True}})
        )

    with pytest.raises(ValidationError, match=r"extra_forbidden|Extra inputs"):
        InfrastructureConfig.model_validate(
            make_config_dict(overrides={"deployment": {"ecs": {"unknown_field": True}}})
        )


def test_registry_defaults_to_ecr_immutable_with_scan_on_push() -> None:
    config = InfrastructureConfig.model_validate(make_config_dict())
    assert config.registry.provider == "ecr"
    assert config.registry.ecr.scan_on_push is True
    assert config.registry.ecr.image_tag_mutability == "IMMUTABLE"

    with pytest.raises(ValidationError):
        config.registry.provider = "dockerhub"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        config.registry.ecr.scan_on_push = False  # type: ignore[misc]
    with pytest.raises(ValidationError):
        config.registry.ecr.image_tag_mutability = "MUTABLE"  # type: ignore[misc]


def test_dockerhub_registry_provider_is_accepted() -> None:
    data = make_config_dict(overrides={"registry": {"provider": "dockerhub"}})
    config = InfrastructureConfig.model_validate(data)
    assert config.registry.provider == "dockerhub"


def test_ecr_registry_configuration_overrides() -> None:
    data = make_config_dict(
        overrides={
            "registry": {
                "provider": "ecr",
                "ecr": {
                    "scan_on_push": False,
                    "image_tag_mutability": "MUTABLE",
                },
            }
        }
    )
    config = InfrastructureConfig.model_validate(data)
    assert config.registry.provider == "ecr"
    assert config.registry.ecr.scan_on_push is False
    assert config.registry.ecr.image_tag_mutability == "MUTABLE"


@pytest.mark.parametrize("bad_provider", ["ghcr", "quay", "ECR", ""])
def test_invalid_registry_provider_is_rejected(bad_provider: str) -> None:
    data = make_config_dict(overrides={"registry": {"provider": bad_provider}})
    with pytest.raises(ValidationError):
        InfrastructureConfig.model_validate(data)


@pytest.mark.parametrize("bad_mutability", ["immutable", "mutable", "LOCKED", ""])
def test_invalid_ecr_image_tag_mutability_is_rejected(bad_mutability: str) -> None:
    data = make_config_dict(
        overrides={"registry": {"ecr": {"image_tag_mutability": bad_mutability}}}
    )
    with pytest.raises(ValidationError):
        InfrastructureConfig.model_validate(data)


def test_unknown_registry_and_ecr_fields_are_rejected() -> None:
    with pytest.raises(ValidationError, match=r"extra_forbidden|Extra inputs"):
        InfrastructureConfig.model_validate(
            make_config_dict(overrides={"registry": {"unknown_field": True}})
        )

    with pytest.raises(ValidationError, match=r"extra_forbidden|Extra inputs"):
        InfrastructureConfig.model_validate(
            make_config_dict(overrides={"registry": {"ecr": {"unknown_field": True}}})
        )


def test_backend_health_check_defaults() -> None:
    config = InfrastructureConfig.model_validate(make_config_dict())
    assert config.backend.health_check_path == "/health"
    assert config.backend.health_check_command is None
    assert config.backend.health_check_interval == 30
    assert config.backend.health_check_timeout == 5
    assert config.backend.health_check_retries == 3
    assert config.backend.health_check_start_period == 30


def test_backend_health_check_custom_configuration() -> None:
    command = ["CMD-SHELL", "curl -f http://localhost:8000/readyz || exit 1"]
    data = make_config_dict(
        overrides={
            "backend": {
                "health_check_path": "/readyz",
                "health_check_command": command,
                "health_check_interval": 60,
                "health_check_timeout": 10,
                "health_check_retries": 5,
                "health_check_start_period": 0,
            }
        }
    )
    config = InfrastructureConfig.model_validate(data)
    assert config.backend.health_check_path == "/readyz"
    assert config.backend.health_check_command == command
    assert config.backend.health_check_interval == 60
    assert config.backend.health_check_timeout == 10
    assert config.backend.health_check_retries == 5
    assert config.backend.health_check_start_period == 0


@pytest.mark.parametrize(
    "bad_command",
    [
        [],
        [""],
        ["   "],
        ["CMD-SHELL", ""],
        ["CMD-SHELL", "   "],
    ],
)
def test_invalid_backend_health_check_command_is_rejected(bad_command: list[str]) -> None:
    data = make_config_dict(overrides={"backend": {"health_check_command": bad_command}})
    with pytest.raises(ValidationError):
        InfrastructureConfig.model_validate(data)


@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    [
        ("health_check_interval", 4),
        ("health_check_interval", 301),
        ("health_check_timeout", 1),
        ("health_check_timeout", 61),
        ("health_check_retries", 0),
        ("health_check_retries", 11),
        ("health_check_start_period", -1),
        ("health_check_start_period", 301),
    ],
)
def test_invalid_backend_health_check_timing_values_are_rejected(
    field_name: str,
    bad_value: int,
) -> None:
    data = make_config_dict(overrides={"backend": {field_name: bad_value}})
    with pytest.raises(ValidationError):
        InfrastructureConfig.model_validate(data)


@pytest.mark.parametrize("bad_path", ["health", "", "/health check", "  "])
def test_invalid_backend_health_check_path_is_rejected(bad_path: str) -> None:
    data = make_config_dict(overrides={"backend": {"health_check_path": bad_path}})
    with pytest.raises(ValidationError):
        InfrastructureConfig.model_validate(data)


def test_ecs_deployment_circuit_breaker_defaults() -> None:
    config = InfrastructureConfig.model_validate(make_config_dict())
    assert config.deployment.ecs.deployment_circuit_breaker_enabled is True
    assert config.deployment.ecs.deployment_circuit_breaker_rollback is True

    with pytest.raises(ValidationError):
        config.deployment.ecs.deployment_circuit_breaker_enabled = False  # type: ignore[misc]
    with pytest.raises(ValidationError):
        config.deployment.ecs.deployment_circuit_breaker_rollback = False  # type: ignore[misc]


@pytest.mark.parametrize(
    ("enabled", "rollback"),
    [
        (True, True),
        (True, False),
        (False, False),
    ],
)
def test_ecs_deployment_circuit_breaker_valid_combinations(
    enabled: bool,
    rollback: bool,
) -> None:
    data = make_config_dict(
        overrides={
            "deployment": {
                "ecs": {
                    "deployment_circuit_breaker_enabled": enabled,
                    "deployment_circuit_breaker_rollback": rollback,
                }
            }
        }
    )
    config = InfrastructureConfig.model_validate(data)
    assert config.deployment.ecs.deployment_circuit_breaker_enabled is enabled
    assert config.deployment.ecs.deployment_circuit_breaker_rollback is rollback


def test_ecs_deployment_circuit_breaker_rejects_rollback_when_disabled() -> None:
    data = make_config_dict(
        overrides={
            "deployment": {
                "ecs": {
                    "deployment_circuit_breaker_enabled": False,
                    "deployment_circuit_breaker_rollback": True,
                }
            }
        }
    )
    with pytest.raises(
        ValidationError,
        match=(
            r"deployment\.ecs\.deployment_circuit_breaker_rollback cannot be true "
            r"when deployment_circuit_breaker_enabled is false\."
        ),
    ):
        InfrastructureConfig.model_validate(data)


def test_database_defaults_to_rds_postgres_16() -> None:
    data = make_config_dict()
    data.pop("database")
    config = InfrastructureConfig.model_validate(data)
    db = config.database
    assert db.enabled is True
    assert db.provider == "rds"
    assert db.engine == "postgres"
    assert db.engine_version == "16"
    assert db.instance_class == "db.t4g.micro"
    assert db.allocated_storage_gib == 20
    assert db.max_allocated_storage_gib == 100
    assert db.storage_type == "gp3"
    assert db.database_name == "appdb"
    assert db.port == 5432
    assert db.backup_retention_days == 1
    assert db.deletion_protection is False
    assert db.encryption_at_rest is True
    assert db.multi_az is False
    assert db.publicly_accessible is False

    with pytest.raises(ValidationError):
        db.instance_class = "db.t4g.large"  # type: ignore[misc]


def test_database_mysql_configuration_is_accepted() -> None:
    data = make_config_dict(
        overrides={
            "database": {
                "provider": "rds",
                "engine": "mysql",
                "engine_version": "8.0",
                "instance_class": "db.r6g.large",
                "allocated_storage_gib": 100,
                "max_allocated_storage_gib": 200,
                "storage_type": "io2",
                "database_name": "AppDB01",
                "port": 3306,
                "backup_retention_days": 7,
            }
        }
    )
    config = InfrastructureConfig.model_validate(data)
    assert config.database.engine == "mysql"
    assert config.database.engine_version == "8.0"
    assert config.database.instance_class == "db.r6g.large"
    assert config.database.allocated_storage_gib == 100
    assert config.database.max_allocated_storage_gib == 200
    assert config.database.storage_type == "io2"
    assert config.database.database_name == "AppDB01"
    assert config.database.port == 3306


@pytest.mark.parametrize(
    ("engine", "expected_port"),
    [
        ("postgres", 5432),
        ("mysql", 3306),
    ],
)
def test_database_default_port_is_engine_aware(engine: str, expected_port: int) -> None:
    data = make_config_dict()
    data["database"] = {"engine": engine}
    config = InfrastructureConfig.model_validate(data)
    assert config.database.port == expected_port

    round_tripped = InfrastructureConfig.model_validate(config.model_dump())
    assert round_tripped.database.port == expected_port


@pytest.mark.parametrize(
    ("engine", "custom_port"),
    [
        ("postgres", 5433),
        ("postgres", 3306),
        ("mysql", 3307),
        ("mysql", 5432),
    ],
)
def test_database_custom_port_is_preserved(engine: str, custom_port: int) -> None:
    data = make_config_dict()
    data["database"] = {"engine": engine, "port": custom_port}
    config = InfrastructureConfig.model_validate(data)
    assert config.database.port == custom_port


@pytest.mark.parametrize(
    ("storage_type", "min_gib"),
    [
        ("gp2", 20),
        ("gp3", 20),
        ("io1", 100),
        ("io2", 100),
    ],
)
def test_database_storage_type_minimums_and_upper_bound(
    storage_type: str,
    min_gib: int,
) -> None:
    at_min = make_config_dict(
        overrides={
            "database": {
                "storage_type": storage_type,
                "allocated_storage_gib": min_gib,
                "max_allocated_storage_gib": min_gib,
            }
        }
    )
    config_min = InfrastructureConfig.model_validate(at_min)
    assert config_min.database.allocated_storage_gib == min_gib
    assert config_min.database.max_allocated_storage_gib == min_gib

    at_max = make_config_dict(
        overrides={
            "database": {
                "storage_type": storage_type,
                "allocated_storage_gib": 65536,
                "max_allocated_storage_gib": 65536,
            }
        }
    )
    config_max = InfrastructureConfig.model_validate(at_max)
    assert config_max.database.allocated_storage_gib == 65536
    assert config_max.database.max_allocated_storage_gib == 65536

    below_min = make_config_dict(
        overrides={
            "database": {
                "storage_type": storage_type,
                "allocated_storage_gib": min_gib - 1,
                "max_allocated_storage_gib": min_gib,
            }
        }
    )
    with pytest.raises(ValidationError, match="allocated_storage_gib"):
        InfrastructureConfig.model_validate(below_min)


def test_database_max_allocated_storage_edge_cases() -> None:
    disabled = make_config_dict(overrides={"database": {"max_allocated_storage_gib": None}})
    assert InfrastructureConfig.model_validate(disabled).database.max_allocated_storage_gib is None

    equal = make_config_dict(
        overrides={
            "database": {
                "allocated_storage_gib": 30,
                "max_allocated_storage_gib": 30,
            }
        }
    )
    assert InfrastructureConfig.model_validate(equal).database.max_allocated_storage_gib == 30

    smaller = make_config_dict(
        overrides={
            "database": {
                "allocated_storage_gib": 50,
                "max_allocated_storage_gib": 40,
            }
        }
    )
    with pytest.raises(
        ValidationError,
        match="max_allocated_storage_gib must be greater than or equal to allocated_storage_gib",
    ):
        InfrastructureConfig.model_validate(smaller)

    io1_max_smaller = make_config_dict(
        overrides={
            "database": {
                "storage_type": "io1",
                "allocated_storage_gib": 100,
                "max_allocated_storage_gib": 80,
            }
        }
    )
    with pytest.raises(
        ValidationError,
        match="max_allocated_storage_gib must be greater than or equal to allocated_storage_gib",
    ):
        InfrastructureConfig.model_validate(io1_max_smaller)


@pytest.mark.parametrize(
    ("overrides", "match_pattern"),
    [
        ({"provider": "aurora"}, "provider"),
        ({"provider": "RDS"}, "provider"),
        ({"engine": "dynamodb"}, "engine"),
        ({"engine": "aurora"}, "engine"),
        ({"engine": "POSTGRES"}, "engine"),
        ({"storage_type": "standard"}, "storage_type"),
        ({"storage_type": "GP3"}, "storage_type"),
        ({"instance_class": "t4g.micro"}, "instance_class"),
        ({"instance_class": "db."}, "instance_class"),
        ({"instance_class": "DB.T4G.MICRO"}, "instance_class"),
        ({"instance_class": "db.t4g"}, "instance_class"),
        ({"instance_class": ""}, "instance_class"),
        ({"allocated_storage_gib": 0}, "allocated_storage_gib"),
        ({"allocated_storage_gib": -10}, "allocated_storage_gib"),
        ({"allocated_storage_gib": 19}, "allocated_storage_gib"),
        ({"allocated_storage_gib": 65537}, "allocated_storage_gib"),
        ({"max_allocated_storage_gib": 0}, "max_allocated_storage_gib"),
        ({"max_allocated_storage_gib": -5}, "max_allocated_storage_gib"),
        ({"max_allocated_storage_gib": 19}, "max_allocated_storage_gib"),
        ({"max_allocated_storage_gib": 65537}, "max_allocated_storage_gib"),
        ({"port": 0}, "port"),
        ({"port": -1}, "port"),
        ({"port": 65536}, "port"),
        ({"backup_retention_days": -1}, "backup_retention_days"),
        ({"backup_retention_days": 36}, "backup_retention_days"),
    ],
)
def test_invalid_database_rds_fields_are_rejected(
    overrides: dict[str, object],
    match_pattern: str,
) -> None:
    data = make_config_dict(overrides={"database": overrides})
    with pytest.raises(ValidationError, match=match_pattern):
        InfrastructureConfig.model_validate(data)


@pytest.mark.parametrize(
    ("engine", "db_name"),
    [
        ("postgres", "appdb"),
        ("postgres", "app_db_1"),
        ("postgres", "App_DB"),
        ("postgres", "a" * 63),
        ("mysql", "appdb"),
        ("mysql", "AppDB1"),
        ("mysql", "a" * 64),
    ],
)
def test_valid_database_names_per_engine(engine: str, db_name: str) -> None:
    data = make_config_dict(overrides={"database": {"engine": engine, "database_name": db_name}})
    config = InfrastructureConfig.model_validate(data)
    assert config.database.database_name == db_name


@pytest.mark.parametrize(
    ("engine", "bad_name"),
    [
        ("postgres", ""),
        ("postgres", "1app"),
        ("postgres", "_app"),
        ("postgres", "app-db"),
        ("postgres", "app db"),
        ("postgres", "a" * 64),
        ("mysql", ""),
        ("mysql", "1app"),
        ("mysql", "app_db"),
        ("mysql", "app-db"),
        ("mysql", "app db"),
        ("mysql", "a" * 65),
    ],
)
def test_invalid_database_names_per_engine_are_rejected(engine: str, bad_name: str) -> None:
    data = make_config_dict(overrides={"database": {"engine": engine, "database_name": bad_name}})
    with pytest.raises(ValidationError, match="database_name"):
        InfrastructureConfig.model_validate(data)


@pytest.mark.parametrize(
    "unknown_field",
    [
        {"password": "secret"},
        {"iops": 3000},
        {"storage_throughput": 125},
    ],
)
def test_unknown_database_fields_are_rejected(unknown_field: dict[str, object]) -> None:
    data = make_config_dict(overrides={"database": unknown_field})
    with pytest.raises(ValidationError, match=r"extra_forbidden|Extra inputs"):
        InfrastructureConfig.model_validate(data)


def test_network_defaults_and_immutability() -> None:
    data = make_config_dict()
    data.pop("network")
    config = InfrastructureConfig.model_validate(data)
    net = config.network
    assert net.cidr == "10.0.0.0/16"
    assert net.max_azs == 2
    assert net.availability_zones is None
    assert net.public_subnet_cidr_mask == 24
    assert net.private_subnet_cidr_mask == 24
    assert net.isolated_subnet_cidr_mask == 24
    assert net.nat_gateways == 1

    with pytest.raises(ValidationError):
        net.cidr = "10.1.0.0/16"  # type: ignore[misc]


def test_network_custom_configuration_and_explicit_azs() -> None:
    data = make_config_dict(
        overrides={
            "network": {
                "cidr": "10.20.0.0/20",
                "max_azs": 2,
                "availability_zones": ["us-east-1a", "us-east-1b", "us-east-1c"],
                "public_subnet_cidr_mask": 26,
                "private_subnet_cidr_mask": 25,
                "isolated_subnet_cidr_mask": 25,
                "nat_gateways": 3,
            }
        }
    )
    config = InfrastructureConfig.model_validate(data)
    assert config.network.cidr == "10.20.0.0/20"
    assert config.network.availability_zones == ["us-east-1a", "us-east-1b", "us-east-1c"]
    assert config.network.nat_gateways == 3


@pytest.mark.parametrize(
    ("overrides", "match_pattern"),
    [
        ({"cidr": "not-a-cidr"}, "Invalid IPv4 VPC CIDR"),
        ({"cidr": "10.0.0.1/16"}, "Invalid IPv4 VPC CIDR"),
        ({"cidr": "10.0.0.0/15"}, "prefix length"),
        ({"cidr": "10.0.0.0/29"}, "prefix length"),
        ({"max_azs": 0}, "max_azs"),
        ({"max_azs": 7}, "max_azs"),
        ({"availability_zones": []}, "availability_zones"),
        ({"availability_zones": ["us-east-1"]}, "Invalid AWS availability zone"),
        ({"availability_zones": ["us-east-1a", "us-east-1a"]}, "Duplicate availability zone"),
        ({"nat_gateways": -1}, "nat_gateways"),
        ({"nat_gateways": 3, "max_azs": 2}, "cannot exceed"),
        (
            {
                "availability_zones": ["us-east-1a", "us-east-1b"],
                "nat_gateways": 3,
            },
            "cannot exceed",
        ),
        (
            {
                "cidr": "10.0.0.0/24",
                "max_azs": 2,
                "public_subnet_cidr_mask": 24,
            },
            "must be larger than the VPC CIDR prefix",
        ),
        (
            {
                "cidr": "10.0.0.0/23",
                "max_azs": 2,
                "public_subnet_cidr_mask": 24,
                "private_subnet_cidr_mask": 24,
                "isolated_subnet_cidr_mask": 24,
            },
            "cannot fit",
        ),
    ],
)
def test_invalid_network_configuration_is_rejected(
    overrides: dict[str, object],
    match_pattern: str,
) -> None:
    data = make_config_dict(overrides={"network": overrides})
    with pytest.raises(ValidationError, match=match_pattern):
        InfrastructureConfig.model_validate(data)


def test_unknown_network_fields_are_rejected() -> None:
    data = make_config_dict(overrides={"network": {"enable_dns_hostnames": True}})
    with pytest.raises(ValidationError, match=r"extra_forbidden|Extra inputs"):
        InfrastructureConfig.model_validate(data)


@pytest.mark.parametrize(
    ("network_overrides", "expected_message"),
    [
        (
            {"max_azs": 1, "nat_gateways": 1},
            r"RDS database requires network\.max_azs >= 2",
        ),
        (
            {"max_azs": 1, "nat_gateways": 0},
            r"RDS database requires network\.max_azs >= 2",
        ),
        (
            {
                "max_azs": 2,
                "availability_zones": ["us-east-1a"],
                "nat_gateways": 1,
            },
            r"RDS database requires at least 2 unique availability zones",
        ),
        (
            {
                "max_azs": 2,
                "availability_zones": ["us-east-1a", "us-east-1a"],
                "nat_gateways": 1,
            },
            r"Duplicate availability zone",
        ),
    ],
)
def test_enabled_rds_requires_at_least_two_availability_zones(
    network_overrides: dict[str, object],
    expected_message: str,
) -> None:
    data = make_config_dict(
        overrides={
            "database": {"enabled": True, "provider": "rds"},
            "network": network_overrides,
        }
    )
    with pytest.raises(ValidationError, match=expected_message):
        InfrastructureConfig.model_validate(data)


@pytest.mark.parametrize(
    "network_overrides",
    [
        {"max_azs": 2, "nat_gateways": 1},
        {"max_azs": 3, "nat_gateways": 1},
        {
            "max_azs": 1,
            "availability_zones": ["us-east-1a", "us-east-1b"],
            "nat_gateways": 1,
        },
    ],
)
def test_enabled_rds_accepts_two_or_more_effective_availability_zones(
    network_overrides: dict[str, object],
) -> None:
    data = make_config_dict(
        overrides={
            "database": {"enabled": True, "provider": "rds"},
            "network": network_overrides,
        }
    )
    config = InfrastructureConfig.model_validate(data)
    assert config.database.enabled is True
    assert config.database.provider == "rds"


@pytest.mark.parametrize(
    "network_overrides",
    [
        {"max_azs": 1, "nat_gateways": 1},
        {"max_azs": 1, "nat_gateways": 0},
        {"availability_zones": ["us-east-1a"], "nat_gateways": 1},
    ],
)
def test_single_az_network_is_allowed_when_rds_is_disabled(
    network_overrides: dict[str, object],
) -> None:
    data = make_config_dict(
        overrides={
            "database": {"enabled": False},
            "network": network_overrides,
        }
    )
    config = InfrastructureConfig.model_validate(data)
    assert config.database.enabled is False
