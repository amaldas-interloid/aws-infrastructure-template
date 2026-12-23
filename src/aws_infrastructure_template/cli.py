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
        description="Validate and inspect infrastructure configurations.",
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s contract {CONTRACT_VERSION}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    validate_parser = subparsers.add_parser("validate")
    validate_parser.add_argument("config", help="Configuration file path.")

    describe_parser = subparsers.add_parser("describe")
    describe_parser.add_argument("config", help="Configuration file path.")

    schema_parser = subparsers.add_parser("export-schema")
    schema_parser.add_argument("--output", help="Optional JSON Schema output path.")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "validate":
            config = load_config(args.config)

            print_json(
                {
                    "valid": True,
                    "contract_version": CONTRACT_VERSION,
                    "project": config.project,
                    "environment": config.environment,
                    "iac_provider": config.iac_provider,
                }
            )

        elif args.command == "describe":
            config = load_config(args.config)
            manifest = build_manifest(config)

            print_json(manifest.model_dump(mode="json"))

        elif args.command == "export-schema":
            if args.output:
                output_path = write_json_schema(args.output)
                print_json({"written": str(output_path)})
            else:
                print_json(export_json_schema())

        else:
            return 2

        return 0

    except ConfigValidationError as exc:
        print_json(
            {
                "valid": False,
                "error": str(exc),
                "details": exc.details,
            },
            file=sys.stderr,
        )
        return 1

    except ConfigLoadError as exc:
        print_json(
            {
                "valid": False,
                "error": str(exc),
                "details": [],
            },
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
