# aws-infrastructure-template

Standalone, reusable AWS infrastructure generator with strict configuration validation, a minimal versioned integration contract, and isolated IaC provider boundaries.

> **Safety Notice (Initial Scaffold Phase):**
> This repository currently synthesizes **zero AWS resources**. It performs no AWS API calls, does not require AWS credentials, and must not be deployed or bootstrapped in this phase. All sample environments use dummy AWS account IDs.

## Architecture Overview

- **Configuration (`src/aws_infrastructure_template/config/`)**: Strict, immutable Pydantic v2 schema, YAML/JSON loader, and JSON Schema exporter. Zero CDK or Terraform imports.
- **Contracts (`src/aws_infrastructure_template/contracts/`)**: Minimal, versioned integration contract (`CONTRACT_VERSION = "1.0.0"`) covering stack naming, governance tags, `DeploymentManifest`, and the `InfraProvider` protocol. Zero CDK or Terraform imports.
- **CDK Provider (`src/aws_infrastructure_template/providers/cdk/`)**: Isolated AWS CDK implementation containing reusable constructs (`FrontendConstruct`, `BackendConstruct`, `DatabaseConstruct`), independently testable stacks (`FrontendStack`, `BackendStack`, `DatabaseStack`), and `build_app()`.
- **Terraform Provider (`src/aws_infrastructure_template/providers/terraform/`)**: Documentation-only placeholder reserving a clean future boundary.
- **Environment Configs (`config/environments/`)**: Declarative `development.yaml`, `staging.yaml`, and `production.yaml` kept separate from code.

See [docs/architecture.md](docs/architecture.md), [docs/configuration.md](docs/configuration.md), and [docs/integration-interface.md](docs/integration-interface.md) for details.

## Setup

Install core validation tooling:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

To enable AWS CDK synthesis tests, also install the `[cdk]` optional extra:

```bash
pip install -e ".[cdk,dev]"
```

## Usage (Offline Only)

Validate an environment configuration:

```bash
aws-infra-template validate config/environments/development.yaml
aws-infra-template validate config/environments/staging.yaml
aws-infra-template validate config/environments/production.yaml
```

Emit the versioned deployment manifest:

```bash
aws-infra-template describe config/environments/production.yaml
```

Export the canonical JSON Schema:

```bash
aws-infra-template export-schema --output config/schemas/infrastructure-config.v1.schema.json
```

Synthesize locally using dummy account IDs (does **not** touch AWS):

```bash
cdk synth -c env=development
cdk synth -c env=staging
cdk synth -c env=production
```

## Testing & Static Checks

```bash
pytest tests/unit          # Configuration, contract, isolation, and CLI unit tests
pytest tests/synthesis     # CDK construct, stack, and zero-resource synthesis tests
ruff check src tests app.py
mypy src
```

## Restrictions in This Phase

- No billable or non-billable AWS resources are defined or generated.
- Do not run `cdk bootstrap`, `cdk deploy`, `cdk destroy`, or any AWS API commands.
- Production configurations use dummy account ID `333333333333` strictly for local validation and synthesis tests.
