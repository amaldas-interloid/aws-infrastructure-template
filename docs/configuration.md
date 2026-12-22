# Configuration Reference

Environment configurations live under `config/environments/` as YAML (or JSON) files and are validated strictly against `InfrastructureConfig` (`schema_version: "1.0"`).

The machine-readable JSON Schema is stored at [infrastructure-config.v1.schema.json](../config/schemas/infrastructure-config.v1.schema.json) and verified against the Python models in unit tests.

## Top-Level Fields

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `schema_version` | `"1.0"` | No (default `"1.0"`) | Configuration schema version. |
| `project` | `string` | Yes | Lowercase kebab-case identifier (3–32 chars). |
| `environment` | `"development" \| "staging" \| "production"` | Yes | Target environment. |
| `iac_provider` | `"cdk" \| "terraform"` | No (default `"cdk"`) | Selected provider backend. |
| `aws.account_id` | `string` | Yes | 12-digit AWS account ID (dummy values allowed offline). |
| `aws.region` | `string` | Yes | Valid AWS region string (e.g., `us-east-1`). |
| `frontend` | `object` | No | Frontend hosting intent (`enabled`, `framework`, `https_only`, `custom_domain`, `spa_routing`). |
| `backend` | `object` | No | Backend service intent (`enabled`, `runtime`, `port`, `health_check_path`, `https_only`, `min_capacity`, `max_capacity`). |
| `database` | `object` | No | Database intent (`enabled`, `engine`, `engine_version`, `backup_retention_days`, `deletion_protection`, `encryption_at_rest`, `multi_az`, `publicly_accessible`). |
| `tags` | `map<string, string>` | No | Up to 20 custom tags. Reserved keys are rejected. |

## Strict Validation Rules

- Unknown fields are rejected everywhere (`extra="forbid"`).
- Config objects are immutable (`frozen=True`).
- At least one of `frontend`, `backend`, or `database` must have `enabled: true`.
- `backend.max_capacity` must be greater than or equal to `backend.min_capacity`.
- Reserved tag keys (`ManagedBy`, `Project`, `Environment`, `IacProvider`, `ContractVersion`) cannot be overridden by custom tags.

## Production Guardrails

When `environment: production`, validation enforces all of the following for enabled components:

- `frontend.https_only` must be `true`.
- `backend.https_only` must be `true`.
- `backend.min_capacity` must be `>= 2`.
- `database.publicly_accessible` must be `false`.
- `database.encryption_at_rest` must be `true`.
- `database.deletion_protection` must be `true`.
- `database.multi_az` must be `true`.
- `database.backup_retention_days` must be `>= 7`.
