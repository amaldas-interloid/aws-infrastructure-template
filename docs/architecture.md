# Architecture

`aws-infrastructure-template` is a standalone, reusable infrastructure generator designed to sit cleanly alongside the other platform repositories:

| Repository | Responsibility |
| --- | --- |
| `organization-repository-bootstrap` | GitHub repositories, branch rules, protections, and permissions |
| `fastapi-starter-template` | Application source code generation |
| `aws-infrastructure-template` | Independent AWS infrastructure configuration, validation, and synthesis |
| `team-cicd-automation` | Reusable CI/CD workflows calling stable repository interfaces |

## Layered Isolation

```text
config/environments/*.yaml  (pure declarative config)
            │
            ▼
aws_infrastructure_template.config     (strict Pydantic v2 validation; zero IaC imports)
            │
            ▼
aws_infrastructure_template.contracts  (minimal versioned contract; zero IaC imports)
            │
     ┌──────┴──────────┐
     ▼                 ▼
providers/cdk/    providers/terraform/
(AWS CDK active)  (documentation-only placeholder)
```

### Hard Dependency Rules

1. **`config/` and `contracts/`** MUST NEVER import `aws_cdk`, `constructs`, `terraform`, or `cdktf`. This invariant is enforced by an automated unit test inspecting AST imports.
2. **`providers/cdk/`** is the sole package importing `aws_cdk` and `constructs`.
3. **`providers/terraform/`** is reserved as a documentation-only placeholder so future Terraform support can be added without modifying or mixing into CDK modules.
4. **Configuration is separate from implementation.** All environment values live under `config/environments/` and conform to the exported JSON Schema in `config/schemas/infrastructure-config.v1.schema.json`.

## Current Phase: Zero-Resource Scaffold

This initial implementation builds the complete packaging, validation, contract, construct, stack, and synthesis pipeline **without creating any AWS resources**:

- Every CDK construct records `scaffold_intent` metadata only.
- Every CDK stack sets environment bindings, governance tags, termination protection (`production` only), and stack metadata only.
- CloudFormation templates synthesized in this phase contain **no `Resources` entries** (verified explicitly by automated synthesis tests).
- All synthesis uses dummy account IDs (`111111111111`, `222222222222`, `333333333333`) and requires no AWS credentials or network calls.
