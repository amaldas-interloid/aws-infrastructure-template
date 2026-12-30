"""Root AWS CDK application entry point.

Reads configuration strictly from CDK context without accessing AWS:
  -c config=<path/to/env.yaml>
  or
  -c env=<development|staging|production> (resolves config/environments/<env>.yaml)
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import aws_cdk as cdk

from aws_infrastructure_template.config import load_config
from aws_infrastructure_template.providers.cdk import build_app
from aws_infrastructure_template.providers.cdk.stacks import GitHubOidcProviderStack


def get_config_path(app: cdk.App) -> Path:
    config = app.node.try_get_context("config")

    if config:
        path = Path(str(config))
        if path.is_absolute():
            return path
        return ROOT_DIR / path

    environment = app.node.try_get_context("env") or "development"
    return ROOT_DIR / "config" / "environments" / f"{environment}.yaml"


def main() -> None:
    app = cdk.App()
    config_path = get_config_path(app)
    config = load_config(config_path)

    build_app(config, app=app)
    GitHubOidcProviderStack(
        app,
        env=cdk.Environment(
            account=config.aws.account_id,
            region=config.aws.region,
        ),
    )
    app.synth()


if __name__ == "__main__":
    main()
