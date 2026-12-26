"""Shared fixtures for unit and CDK synthesis tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from aws_infrastructure_template.config import InfrastructureConfig

REPO_ROOT = Path(__file__).resolve().parent.parent
ENVIRONMENTS_DIR = REPO_ROOT / "config" / "environments"
SCHEMA_FILE = REPO_ROOT / "config" / "schemas" / "infrastructure-config.v1.schema.json"


def make_config_dict(
    *,
    environment: str = "development",
    account_id: str = "111111111111",
    region: str = "us-east-1",
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a valid baseline config mapping for tests."""
    is_prod = environment == "production"
    data: dict[str, Any] = {
        "schema_version": "1.0",
        "project": "sample-app",
        "environment": environment,
        "iac_provider": "cdk",
        "aws": {
            "account_id": account_id,
            "region": region,
        },
        "network": {
            "cidr": "10.0.0.0/16",
            "max_azs": 2,
            "public_subnet_cidr_mask": 24,
            "private_subnet_cidr_mask": 24,
            "isolated_subnet_cidr_mask": 24,
            "nat_gateways": 2 if is_prod else 1,
        },
        "frontend": {
            "enabled": True,
            "framework": "react",
            "https_only": True,
            "custom_domain": None,
            "spa_routing": True,
        },
        "backend": {
            "enabled": True,
            "runtime": "fastapi",
            "port": 8000,
            "health_check_path": "/health",
            "https_only": True,
            "min_capacity": 2 if is_prod else 1,
            "max_capacity": 6 if is_prod else 2,
        },
        "database": {
            "enabled": True,
            "provider": "rds",
            "engine": "postgres",
            "engine_version": "16",
            "instance_class": "db.t4g.medium" if is_prod else "db.t4g.micro",
            "allocated_storage_gib": 50 if is_prod else 20,
            "max_allocated_storage_gib": 200 if is_prod else 50,
            "storage_type": "gp3",
            "database_name": "appdb",
            "port": 5432,
            "backup_retention_days": 14 if is_prod else 1,
            "deletion_protection": is_prod,
            "encryption_at_rest": True,
            "multi_az": is_prod,
            "publicly_accessible": False,
        },
        "tags": {
            "Owner": "platform-team",
        },
    }
    if overrides:
        for key, value in overrides.items():
            if isinstance(value, dict) and isinstance(data.get(key), dict):
                data[key] = {**data[key], **value}
            else:
                data[key] = value
    return data


@pytest.fixture
def dev_config() -> InfrastructureConfig:
    return InfrastructureConfig.model_validate(make_config_dict(environment="development"))


@pytest.fixture
def staging_config() -> InfrastructureConfig:
    return InfrastructureConfig.model_validate(
        make_config_dict(environment="staging", account_id="222222222222")
    )


@pytest.fixture
def prod_config() -> InfrastructureConfig:
    return InfrastructureConfig.model_validate(
        make_config_dict(environment="production", account_id="333333333333")
    )
