"""Unit tests for YAML/JSON configuration loading and error reporting."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aws_infrastructure_template.config import (
    CDK_DEFAULT_ACCOUNT_ENV,
    CDK_DEFAULT_REGION_ENV,
    AwsTargetConfig,
    ConfigLoadError,
    ConfigValidationError,
    load_config,
    parse_config_mapping,
    resolve_aws_target,
)
from tests.conftest import ENVIRONMENTS_DIR, make_config_dict


def _config_without_aws(environment: str = "development") -> dict[str, object]:
    data = make_config_dict(environment=environment)
    data.pop("aws")
    return data


@pytest.mark.parametrize(
    ("env_name", "account_id", "region"),
    [
        ("development", "111111111111", "us-east-1"),
        ("staging", "222222222222", "eu-west-1"),
        ("production", "333333333333", "ap-southeast-1"),
    ],
)
def test_repository_environment_configs_load_cleanly(
    env_name: str,
    account_id: str,
    region: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(CDK_DEFAULT_ACCOUNT_ENV, account_id)
    monkeypatch.setenv(CDK_DEFAULT_REGION_ENV, region)

    config = load_config(ENVIRONMENTS_DIR / f"{env_name}.yaml")
    assert config.environment == env_name
    assert config.aws.account_id == account_id
    assert config.aws.region == region
    assert config.iac_provider == "cdk"
    assert config.deployment.provider == "ecs"
    assert config.deployment.ecs.launch_type == "FARGATE"
    assert config.deployment.ecs.enable_load_balancer is True
    assert config.network.cidr == "10.0.0.0/16"
    assert config.network.max_azs == 2
    assert config.network.public_subnet_cidr_mask == 24
    assert config.network.private_subnet_cidr_mask == 24
    assert config.network.isolated_subnet_cidr_mask == 24
    assert config.network.nat_gateways == (2 if env_name == "production" else 1)
    if env_name == "development":
        assert config.database.provider == "external"
        assert config.database.engine == "postgres"
        assert (
            config.database.database_host
            == "ep-small-waterfall-bnryrwvw-pooler.c-10.us-east-2.aws.neon.tech"
        )
        assert config.database.database_name == "neondb"
        assert config.database.port == 5432
    else:
        assert config.database.provider == "rds"
        assert config.database.engine == "postgres"
        assert config.database.engine_version == "16"
        assert config.database.storage_type == "gp3"
        assert config.database.database_name == "appdb"
        assert config.database.port == 5432
        assert config.database.max_allocated_storage_gib is not None
        assert config.database.max_allocated_storage_gib >= config.database.allocated_storage_gib


def test_env_var_resolution_strips_whitespace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CDK_DEFAULT_ACCOUNT_ENV, "  444444444444  ")
    monkeypatch.setenv(CDK_DEFAULT_REGION_ENV, "  eu-central-1  ")

    config = parse_config_mapping(_config_without_aws())
    assert config.aws.account_id == "444444444444"
    assert config.aws.region == "eu-central-1"


def test_explicit_config_overrides_take_precedence_over_env_vars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(CDK_DEFAULT_ACCOUNT_ENV, "111111111111")
    monkeypatch.setenv(CDK_DEFAULT_REGION_ENV, "us-east-1")

    both_explicit = make_config_dict(account_id="999999999999", region="eu-west-2")
    config = parse_config_mapping(both_explicit)
    assert config.aws.account_id == "999999999999"
    assert config.aws.region == "eu-west-2"

    account_only = _config_without_aws()
    account_only["aws"] = {"account_id": "888888888888"}
    config_account = parse_config_mapping(account_only)
    assert config_account.aws.account_id == "888888888888"
    assert config_account.aws.region == "us-east-1"

    region_only = _config_without_aws()
    region_only["aws"] = {"region": "ap-northeast-1"}
    config_region = parse_config_mapping(region_only)
    assert config_region.aws.account_id == "111111111111"
    assert config_region.aws.region == "ap-northeast-1"


def test_missing_account_id_raises_validation_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(CDK_DEFAULT_ACCOUNT_ENV, raising=False)
    monkeypatch.setenv(CDK_DEFAULT_REGION_ENV, "us-east-1")

    with pytest.raises(ConfigValidationError, match="CDK_DEFAULT_ACCOUNT") as exc_info:
        parse_config_mapping(_config_without_aws())
    assert any("aws.account_id" in detail for detail in exc_info.value.details)
    assert not any("aws.region" in detail for detail in exc_info.value.details)


def test_empty_account_id_env_var_raises_validation_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(CDK_DEFAULT_ACCOUNT_ENV, "   ")
    monkeypatch.setenv(CDK_DEFAULT_REGION_ENV, "us-east-1")

    with pytest.raises(ConfigValidationError, match="CDK_DEFAULT_ACCOUNT"):
        parse_config_mapping(_config_without_aws())


def test_missing_region_raises_validation_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CDK_DEFAULT_ACCOUNT_ENV, "111111111111")
    monkeypatch.delenv(CDK_DEFAULT_REGION_ENV, raising=False)

    with pytest.raises(ConfigValidationError, match="CDK_DEFAULT_REGION") as exc_info:
        parse_config_mapping(_config_without_aws())
    assert any("aws.region" in detail for detail in exc_info.value.details)
    assert not any("aws.account_id" in detail for detail in exc_info.value.details)


def test_empty_region_env_var_raises_validation_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CDK_DEFAULT_ACCOUNT_ENV, "111111111111")
    monkeypatch.setenv(CDK_DEFAULT_REGION_ENV, "")

    with pytest.raises(ConfigValidationError, match="CDK_DEFAULT_REGION"):
        parse_config_mapping(_config_without_aws())


def test_missing_account_and_region_reports_both(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(CDK_DEFAULT_ACCOUNT_ENV, raising=False)
    monkeypatch.delenv(CDK_DEFAULT_REGION_ENV, raising=False)

    with pytest.raises(ConfigValidationError) as exc_info:
        load_config(ENVIRONMENTS_DIR / "development.yaml")
    details = exc_info.value.details
    assert any("CDK_DEFAULT_ACCOUNT" in detail for detail in details)
    assert any("CDK_DEFAULT_REGION" in detail for detail in details)


def test_invalid_env_var_values_raise_validation_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CDK_DEFAULT_ACCOUNT_ENV, "not-12-digits")
    monkeypatch.setenv(CDK_DEFAULT_REGION_ENV, "INVALID_REGION")

    with pytest.raises(ConfigValidationError) as exc_info:
        parse_config_mapping(_config_without_aws())
    details = exc_info.value.details
    assert any("CDK_DEFAULT_ACCOUNT" in detail for detail in details)
    assert any("CDK_DEFAULT_REGION" in detail for detail in details)


def test_invalid_explicit_values_do_not_fall_back_to_env_vars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(CDK_DEFAULT_ACCOUNT_ENV, "111111111111")
    monkeypatch.setenv(CDK_DEFAULT_REGION_ENV, "us-east-1")

    with pytest.raises(ConfigValidationError, match="account_id"):
        parse_config_mapping(make_config_dict(account_id=""))

    with pytest.raises(ConfigValidationError, match="Invalid AWS region"):
        parse_config_mapping(make_config_dict(region=""))


@pytest.mark.parametrize(
    ("account_id", "region"),
    [
        ("111111111111", "us-east-1"),
        ("222222222222", "eu-west-1"),
        ("333333333333", "ap-south-1"),
        ("444444444444", "us-west-2"),
    ],
)
def test_reusable_env_config_accepts_different_account_region_combinations(
    account_id: str,
    region: str,
) -> None:
    config = load_config(
        ENVIRONMENTS_DIR / "production.yaml",
        environ={
            CDK_DEFAULT_ACCOUNT_ENV: account_id,
            CDK_DEFAULT_REGION_ENV: region,
        },
    )
    assert config.environment == "production"
    assert config.aws.account_id == account_id
    assert config.aws.region == region


def test_resolve_aws_target_direct() -> None:
    explicit = AwsTargetConfig(account_id="555555555555", region="ca-central-1")
    assert resolve_aws_target(explicit, environ={}) == ("555555555555", "ca-central-1")

    unset = AwsTargetConfig()
    assert resolve_aws_target(
        unset,
        environ={
            CDK_DEFAULT_ACCOUNT_ENV: "666666666666",
            CDK_DEFAULT_REGION_ENV: "eu-north-1",
        },
    ) == ("666666666666", "eu-north-1")

    with pytest.raises(ConfigValidationError, match="CDK_DEFAULT_ACCOUNT"):
        resolve_aws_target(unset, environ={CDK_DEFAULT_REGION_ENV: "eu-north-1"})


def test_json_configuration_loads_cleanly(tmp_path: Path) -> None:
    config_file = tmp_path / "dev.json"
    config_file.write_text(json.dumps(make_config_dict()), encoding="utf-8")

    config = load_config(config_file)
    assert config.project == "sample-app"
    assert config.aws.account_id == "111111111111"


def test_missing_file_raises_load_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigLoadError, match="not found"):
        load_config(tmp_path / "missing.yaml")


def test_unsupported_extension_raises_load_error(tmp_path: Path) -> None:
    bad_file = tmp_path / "config.toml"
    bad_file.write_text("project = 'sample-app'\n", encoding="utf-8")
    with pytest.raises(ConfigLoadError, match="Unsupported configuration file format"):
        load_config(bad_file)


def test_malformed_yaml_raises_load_error(tmp_path: Path) -> None:
    bad_yaml = tmp_path / "broken.yaml"
    bad_yaml.write_text("project: [unclosed\n", encoding="utf-8")
    with pytest.raises(ConfigLoadError, match="Failed to parse"):
        load_config(bad_yaml)


def test_non_mapping_root_raises_load_error(tmp_path: Path) -> None:
    list_yaml = tmp_path / "list.yaml"
    list_yaml.write_text("- item1\n- item2\n", encoding="utf-8")
    with pytest.raises(ConfigLoadError, match="must be a mapping"):
        load_config(list_yaml)


def test_schema_violation_raises_structured_validation_error(tmp_path: Path) -> None:
    bad_json = tmp_path / "invalid.json"
    bad_json.write_text(json.dumps(make_config_dict(account_id="bad")), encoding="utf-8")
    with pytest.raises(ConfigValidationError) as exc_info:
        load_config(bad_json)
    assert exc_info.value.details
    assert any("account_id" in detail for detail in exc_info.value.details)
