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

    with pytest.raises(ValidationError):
        config.deployment.provider = "ec2"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        config.deployment.ecs.launch_type = "EC2"  # type: ignore[misc]


def test_ecs_deployment_configuration_overrides() -> None:
    data = make_config_dict(
        overrides={
            "deployment": {
                "provider": "ecs",
                "ecs": {
                    "launch_type": "EC2",
                    "enable_load_balancer": False,
                },
            }
        }
    )
    config = InfrastructureConfig.model_validate(data)
    assert config.deployment.provider == "ecs"
    assert config.deployment.ecs.launch_type == "EC2"
    assert config.deployment.ecs.enable_load_balancer is False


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
