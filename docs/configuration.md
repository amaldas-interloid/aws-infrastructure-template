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
| `aws` | `object` | No | Optional explicit AWS target overrides (`account_id`, `region`). When omitted, resolved dynamically from `CDK_DEFAULT_ACCOUNT` and `CDK_DEFAULT_REGION`. |
| `aws.account_id` | `string \| null` | No | Optional explicit 12-digit AWS account ID override. Defaults to `CDK_DEFAULT_ACCOUNT`. |
| `aws.region` | `string \| null` | No | Optional explicit AWS region override (e.g., `us-east-1`). Defaults to `CDK_DEFAULT_REGION`. |
| `network` | `object` | No | Shared VPC configuration (`cidr`, `max_azs`, `availability_zones`, `public_subnet_cidr_mask`, `private_subnet_cidr_mask`, `isolated_subnet_cidr_mask`, `nat_gateways`). |
| `frontend` | `object` | No | Frontend hosting intent (`enabled`, `framework`, `https_only`, `custom_domain`, `spa_routing`). |
| `backend` | `object` | No | Backend service intent (`enabled`, `runtime`, `port`, `health_check_path`, `https_only`, `min_capacity`, `max_capacity`). |
| `database` | `object` | No | Amazon RDS database configuration (`enabled`, `provider`, `engine`, `engine_version`, `instance_class`, `allocated_storage_gib`, `max_allocated_storage_gib`, `storage_type`, `database_name`, `port`, `backup_retention_days`, `deletion_protection`, `encryption_at_rest`, `multi_az`, `publicly_accessible`). |
| `tags` | `map<string, string>` | No | Up to 20 custom tags. Reserved keys are rejected. |

## AWS Account and Region Resolution

Environment YAML files under `config/environments/` intentionally omit hardcoded AWS account IDs and regions so the same `development`, `staging`, and `production` definitions can be reused across accounts and regions.

Resolution follows this strict precedence:

1. **Account ID**: explicit `aws.account_id` in the config file, otherwise `CDK_DEFAULT_ACCOUNT`.
2. **Region**: explicit `aws.region` in the config file, otherwise `CDK_DEFAULT_REGION`.

If either value cannot be resolved (unset, empty, or invalid format), configuration loading raises a `ConfigValidationError` describing the missing or invalid field. No dummy or hardcoded fallbacks are applied.

### Local Usage with AWS CLI Profiles

Configure your AWS CLI profile with its target region (for example, in `~/.aws/config`), then invoke CDK with `--profile` or `AWS_PROFILE`. The CDK CLI automatically resolves the profile's account ID and configured region into `CDK_DEFAULT_ACCOUNT` and `CDK_DEFAULT_REGION` before running the app:

```bash
# Using --profile
cdk synth -c env=development --profile my-dev-profile

# Using AWS_PROFILE
AWS_PROFILE=my-staging-profile cdk synth -c env=staging
```

When running the standalone validation CLI locally without CDK, supply the variables explicitly:

```bash
CDK_DEFAULT_ACCOUNT=111111111111 CDK_DEFAULT_REGION=us-east-1 \
  aws-infra-template validate config/environments/development.yaml
```

### CI/CD Usage with Environment Variables

In CI/CD pipelines, export `CDK_DEFAULT_ACCOUNT` and `CDK_DEFAULT_REGION` (typically derived from your assumed IAM role / OIDC credentials and deployment matrix):

```bash
export CDK_DEFAULT_ACCOUNT=222222222222
export CDK_DEFAULT_REGION=us-west-2

aws-infra-template validate config/environments/staging.yaml
aws-infra-template describe config/environments/staging.yaml
cdk synth -c env=staging
```

Example GitHub Actions step:

```yaml
- name: Validate and synthesize infrastructure
  env:
    CDK_DEFAULT_ACCOUNT: ${{ vars.AWS_ACCOUNT_ID }}
    CDK_DEFAULT_REGION: ${{ vars.AWS_REGION }}
  run: |
    aws-infra-template validate config/environments/${{ matrix.environment }}.yaml
    cdk synth -c env=${{ matrix.environment }}
```

### Explicit Account or Region Overrides

If a specific environment intentionally must pin an account ID or region, add an optional `aws:` block in that config file. Explicit values always take precedence over `CDK_DEFAULT_ACCOUNT` and `CDK_DEFAULT_REGION`:

```yaml
aws:
  account_id: "111111111111"
  region: us-east-1
```

You can also override only one field (for example, pinning `aws.region` while still resolving `aws.account_id` from `CDK_DEFAULT_ACCOUNT`).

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

## Database (Amazon RDS) Validation Rules

Credentials, passwords, secret values, and AWS account IDs must never be placed in configuration files.

- `provider`: `"rds"` (default `"rds"`).
- `engine`: `"postgres"` or `"mysql"` (default `"postgres"`).
- `engine_version`: non-empty string, 1–20 characters (default `"16"`).
- `instance_class`: RDS instance class format such as `db.t4g.micro` or `db.r6g.large` (default `"db.t4g.micro"`).
- `allocated_storage_gib`: integer within the RDS-supported range for `storage_type` (default `20`):
  - `gp2` / `gp3`: `20..65536` GiB
  - `io1` / `io2`: `100..65536` GiB
- `max_allocated_storage_gib`: integer `20..65536` and `>= allocated_storage_gib`, or `null` to disable storage autoscaling (default `100`).
- `storage_type`: `"gp2"`, `"gp3"`, `"io1"`, or `"io2"` (default `"gp3"`). Provisioned IOPS (`iops`) and throughput (`storage_throughput`) are currently out of scope.
- `database_name`:
  - PostgreSQL: 1–63 characters, starts with a letter, letters/digits/underscores only (default `"appdb"`).
  - MySQL: 1–64 characters, starts with a letter, alphanumeric characters only (default `"appdb"`).
- `port`: integer `1..65535`; when omitted, defaults to `5432` for `postgres` and `3306` for `mysql`. Explicitly configured custom ports are preserved.
- `backup_retention_days`: integer `0..35` (default `1`; must be `>= 7` in `production`).

## Shared VPC Networking (`network`)

`NetworkStack` owns a single shared VPC with three subnet tiers (`PUBLIC`, `PRIVATE_WITH_EGRESS`, and `PRIVATE_ISOLATED`). Both `BackendStack` (ALB in `PUBLIC`, ECS tasks in `PRIVATE_WITH_EGRESS`) and `DatabaseStack` (planned RDS placement in `PRIVATE_ISOLATED`) consume this shared VPC via one-way dependencies.

- `cidr`: IPv4 CIDR block with prefix `/16`–`/28` and no host bits set (default `"10.0.0.0/16"`).
- `max_azs`: integer `1..6` (default `2`). Ignored when `availability_zones` is explicitly set.
- `availability_zones`: optional non-empty list of unique AWS AZ names (e.g., `["us-east-1a", "us-east-1b"]`).
- `public_subnet_cidr_mask`: integer `16..28` (default `24`). Must be strictly larger than the VPC CIDR prefix.
- `private_subnet_cidr_mask`: integer `16..28` (default `24`). Must be strictly larger than the VPC CIDR prefix.
- `isolated_subnet_cidr_mask`: integer `16..28` (default `24`). Must be strictly larger than the VPC CIDR prefix.
- `nat_gateways`: integer `0..6` (default `1`). Cannot exceed the active availability zone count.
- **RDS Availability Zone requirement:** when `database.enabled: true` and `database.provider: "rds"`, at least 2 effective Availability Zones are required across all environments (`availability_zones` must contain at least 2 unique AZ names when set; otherwise `max_azs >= 2`). One-AZ networking remains valid when the database is disabled.
- Capacity validation ensures the VPC CIDR can accommodate all three subnet tiers across the configured availability zones.
