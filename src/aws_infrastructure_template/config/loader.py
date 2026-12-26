"""Strict YAML/JSON loader for infrastructure configuration files."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from aws_infrastructure_template.config.schema import AwsTargetConfig, InfrastructureConfig

CDK_DEFAULT_ACCOUNT_ENV = "CDK_DEFAULT_ACCOUNT"
CDK_DEFAULT_REGION_ENV = "CDK_DEFAULT_REGION"


class ConfigLoadError(Exception):
    """Raised when a configuration file cannot be read or parsed."""


class ConfigValidationError(Exception):
    """Raised when parsed configuration data violates the schema or policies."""

    def __init__(self, message: str, *, details: list[str] | None = None) -> None:
        super().__init__(message)
        self.details = details or []


def resolve_aws_target(
    aws: AwsTargetConfig,
    *,
    source: str = "<memory>",
    environ: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    """Resolve AWS account ID and region from explicit config or CDK environment variables."""
    env = os.environ if environ is None else environ
    errors: list[str] = []

    account_id = aws.account_id
    if account_id is None:
        raw_account = env.get(CDK_DEFAULT_ACCOUNT_ENV, "").strip()
        if not raw_account:
            errors.append(
                f"aws.account_id: missing AWS account ID. Set {CDK_DEFAULT_ACCOUNT_ENV} "
                "(populated by AWS CDK from the selected AWS CLI profile) or specify "
                "aws.account_id explicitly."
            )
        else:
            try:
                account_id = AwsTargetConfig(account_id=raw_account).account_id
            except ValidationError as exc:
                for err in exc.errors(include_url=False):
                    errors.append(f"aws.account_id (from {CDK_DEFAULT_ACCOUNT_ENV}): {err['msg']}")

    region = aws.region
    if region is None:
        raw_region = env.get(CDK_DEFAULT_REGION_ENV, "").strip()
        if not raw_region:
            errors.append(
                f"aws.region: missing AWS region. Set {CDK_DEFAULT_REGION_ENV} "
                "(populated by AWS CDK from the selected AWS CLI profile) or specify "
                "aws.region explicitly."
            )
        else:
            try:
                region = AwsTargetConfig(region=raw_region).region
            except ValidationError as exc:
                for err in exc.errors(include_url=False):
                    errors.append(f"aws.region (from {CDK_DEFAULT_REGION_ENV}): {err['msg']}")

    if errors or account_id is None or region is None:
        summary = f"Invalid configuration in {source}: " + "; ".join(errors)
        raise ConfigValidationError(summary, details=errors)

    return account_id, region


def parse_config_mapping(
    data: Mapping[str, Any],
    *,
    source: str = "<memory>",
    environ: Mapping[str, str] | None = None,
) -> InfrastructureConfig:
    """Validate an already-parsed mapping into an InfrastructureConfig."""
    try:
        config = InfrastructureConfig.model_validate(dict(data))
    except ValidationError as exc:
        details = [
            f"{'.'.join(str(part) for part in err['loc']) or '<root>'}: {err['msg']}"
            for err in exc.errors(include_url=False)
        ]
        summary = f"Invalid configuration in {source}: " + "; ".join(details)
        raise ConfigValidationError(summary, details=details) from exc

    account_id, region = resolve_aws_target(config.aws, source=source, environ=environ)
    if config.aws.account_id == account_id and config.aws.region == region:
        return config
    return config.model_copy(update={"aws": AwsTargetConfig(account_id=account_id, region=region)})


def load_config(
    path: str | Path,
    *,
    environ: Mapping[str, str] | None = None,
) -> InfrastructureConfig:
    """Load and strictly validate a YAML or JSON configuration file."""
    config_path = Path(path)
    if not config_path.is_file():
        raise ConfigLoadError(f"Configuration file not found: {config_path}")

    suffix = config_path.suffix.lower()
    raw_text = config_path.read_text(encoding="utf-8")

    try:
        if suffix == ".json":
            parsed = json.loads(raw_text)
        elif suffix in {".yaml", ".yml"}:
            parsed = yaml.safe_load(raw_text)
        else:
            raise ConfigLoadError(
                f"Unsupported configuration file format {suffix!r} for {config_path}. "
                "Use .yaml, .yml, or .json."
            )
    except (json.JSONDecodeError, yaml.YAMLError) as exc:
        raise ConfigLoadError(f"Failed to parse {config_path}: {exc}") from exc

    if not isinstance(parsed, Mapping):
        type_name = type(parsed).__name__
        raise ConfigLoadError(
            f"Configuration root in {config_path} must be a mapping/object, got {type_name}."
        )

    return parse_config_mapping(parsed, source=str(config_path), environ=environ)
