"""Unit tests for YAML/JSON configuration loading and error reporting."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aws_infrastructure_template.config import (
    ConfigLoadError,
    ConfigValidationError,
    load_config,
)
from tests.conftest import ENVIRONMENTS_DIR, make_config_dict


@pytest.mark.parametrize("env_name", ["development", "staging", "production"])
def test_repository_environment_configs_load_cleanly(env_name: str) -> None:
    config = load_config(ENVIRONMENTS_DIR / f"{env_name}.yaml")
    assert config.environment == env_name
    assert config.iac_provider == "cdk"
    assert config.deployment.provider == "ecs"
    assert config.deployment.ecs.launch_type == "FARGATE"
    assert config.deployment.ecs.enable_load_balancer is True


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
