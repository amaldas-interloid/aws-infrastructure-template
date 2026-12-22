"""Stable CLI interface for developers and CI/CD workflows (zero AWS API calls)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any, TextIO

from aws_infrastructure_template.config import (
    ConfigLoadError,
    ConfigValidationError,
    export_json_schema,
    load_config,
    write_json_schema,
)
from aws_infrastructure_template.contracts import CONTRACT_VERSION, build_manifest


def print_json(data: dict[str, Any], *, file: TextIO | None = None) -> None:
    if file is None:
        file = sys.stdout
    print(json.dumps(data, indent=2, sort_keys=True), file=file)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aws-infra-template",
        description="Validate and inspect aws-infrastructure-template configurations offline.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s contract {CONTRACT_VERSION}",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate_cmd = subparsers.add_parser(
        "validate",
        help="Strictly validate a YAML or JSON configuration file.",
    )
    validate_cmd.add_argument("config", help="Path to the environment configuration file.")

    describe_cmd = subparsers.add_parser(
        "describe",
        help="Emit the versioned DeploymentManifest JSON for a configuration file.",
    )
    describe_cmd.add_argument("config", help="Path to the environment configuration file.")

    schema_cmd = subparsers.add_parser(
        "export-schema",
        help="Print or write the canonical JSON Schema for configuration files.",
    )
    schema_cmd.add_argument(
        "--output",
        help="Optional output path to write the JSON Schema file.",
    )

    return parser


def run_validate(config_path: str) -> None:
    config = load_config(config_path)
    payload = {
        "valid": True,
        "contract_version": CONTRACT_VERSION,
        "project": config.project,
        "environment": config.environment,
        "iac_provider": config.iac_provider,
    }
    print_json(payload)


def run_describe(config_path: str) -> None:
    config = load_config(config_path)
    manifest = build_manifest(config)
    print_json(manifest.model_dump(mode="json"))


def run_export_schema(output_path: str | None) -> None:
    if output_path:
        written = write_json_schema(output_path)
        print_json({"written": str(written)})
    else:
        print_json(export_json_schema())


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "validate":
            run_validate(args.config)
            return 0
        elif args.command == "describe":
            run_describe(args.config)
            return 0
        elif args.command == "export-schema":
            run_export_schema(args.output)
            return 0
        else:
            return 2

    except ConfigValidationError as exc:
        error_payload = {
            "valid": False,
            "error": str(exc),
            "details": exc.details,
        }
        print_json(error_payload, file=sys.stderr)
        return 1

    except ConfigLoadError as exc:
        error_payload = {
            "valid": False,
            "error": str(exc),
            "details": [],
        }
        print_json(error_payload, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
