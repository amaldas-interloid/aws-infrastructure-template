"""Strict YAML/JSON loader for infrastructure configuration files."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from aws_infrastructure_template.config.schema import InfrastructureConfig


class ConfigLoadError(Exception):
    """Raised when a configuration file cannot be read or parsed."""


class ConfigValidationError(Exception):
    """Raised when parsed configuration data violates the schema or policies."""

    def __init__(self, message: str, *, details: list[str] | None = None) -> None:
        super().__init__(message)
        self.details = details or []


def parse_config_mapping(
    data: Mapping[str, Any],
    *,
    source: str = "<memory>",
) -> InfrastructureConfig:
    """Validate an already-parsed mapping into an InfrastructureConfig."""
    try:
        return InfrastructureConfig.model_validate(dict(data))
    except ValidationError as exc:
        details = [
            f"{'.'.join(str(part) for part in err['loc']) or '<root>'}: {err['msg']}"
            for err in exc.errors(include_url=False)
        ]
        summary = f"Invalid configuration in {source}: " + "; ".join(details)
        raise ConfigValidationError(summary, details=details) from exc


def load_config(path: str | Path) -> InfrastructureConfig:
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

    return parse_config_mapping(parsed, source=str(config_path))
