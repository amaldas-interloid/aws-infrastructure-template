# Integration Interface

This document defines the minimal, versioned contract (`CONTRACT_VERSION = "1.0.0"`, `CONFIG_SCHEMA_VERSION = "1.0"`) that external repositories integrate with.

## 1. Configuration Schema

External generators (such as `fastapi-starter-template` or `team-cicd-automation`) produce or validate environment configs against:

- `config/schemas/infrastructure-config.v1.schema.json`
- Or via CLI:

```bash
aws-infra-template export-schema --output path/to/schema.json
```

## 2. Deterministic CLI Commands

All CLI commands operate **offline** with zero AWS API calls and return structured JSON:

| Command | Exit `0` | Exit `1` | Output |
| --- | --- | --- | --- |
| `aws-infra-template validate <file>` | Valid config | Missing, malformed, or policy-invalid config | JSON validity summary (`valid`, `contract_version`, `project`, `environment`, `iac_provider`) |
| `aws-infra-template describe <file>` | Valid config | Invalid config | Versioned `DeploymentManifest` JSON |
| `aws-infra-template export-schema [--output <file>]` | Export succeeded | — | Canonical JSON Schema |

## 3. Deployment Manifest Shape

`describe` emits a stable `DeploymentManifest` containing:

- `contract_version` (`"1.0.0"`)
- `schema_version` (`"1.0"`)
- `project`, `environment`, `iac_provider`
- `aws_account_id`, `aws_region` (resolved from explicit `aws:` overrides or `CDK_DEFAULT_ACCOUNT` / `CDK_DEFAULT_REGION`; `validate` and `describe` exit `1` if either cannot be resolved)
- `stacks`: ordered descriptors for `network`, `frontend`, `backend`, `database`, each containing:
  - `component`, `stack_name` (`<project>-<environment>-<component>`), `enabled`
  - `account_id`, `region`, `description`, `planned_outputs`
- `tags`: merged user tags plus immutable governance tags

## 4. Provider Extension Contract

Future IaC providers (such as Terraform) implement `aws_infrastructure_template.contracts.provider.InfraProvider`:

- `name: str`
- `validate(config: InfrastructureConfig) -> None`
- `describe(config: InfrastructureConfig) -> DeploymentManifest`

## 5. Repository Integration Guidelines

- **`organization-repository-bootstrap`**: Provisions this repo and protects `main`; does not embed infra config or CDK code.
- **`fastapi-starter-template`**: Emits compatible app metadata (e.g., `runtime: fastapi`, `port`, `health_check_path`) without importing CDK modules.
- **`team-cicd-automation`**: Calls `aws-infra-template validate` and `aws-infra-template describe` first, treating `contract_version` as a SemVer compatibility boundary.
