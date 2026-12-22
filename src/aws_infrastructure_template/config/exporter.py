"""Export the provider-agnostic JSON Schema for external repository integration."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aws_infrastructure_template.config.schema import InfrastructureConfig


def export_json_schema() -> dict[str, Any]:
    """Generate the canonical JSON Schema dictionary for InfrastructureConfig."""
    schema = InfrastructureConfig.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = (
        "https://example.invalid/aws-infrastructure-template/"
        "infrastructure-config.v1.schema.json"
    )
    return schema


def write_json_schema(output_path: str | Path) -> Path:
    """Write the canonical JSON Schema to disk with deterministic formatting."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    schema = export_json_schema()
    target.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target
