# Terraform Provider (Placeholder)

This directory reserves the isolated boundary for a future Terraform implementation of `aws-infrastructure-template`.

**Status:** Documentation-only placeholder. No Terraform modules, HCL files, or Python bindings exist in this phase.

## Design Rules for Future Implementation

When Terraform support is added later:

1. **No mixing with CDK:** Terraform modules, templates, and Python wrappers must live strictly inside `providers/terraform/` and must never import from `providers/cdk/`, `aws_cdk`, or `constructs`.
2. **Shared inputs only:** Consume the provider-agnostic `InfrastructureConfig` schema (`aws_infrastructure_template.config`) and the stable contract (`aws_infrastructure_template.contracts`).
3. **Implement `InfraProvider`:** Provide a `TerraformProvider` class conforming to `aws_infrastructure_template.contracts.provider.InfraProvider` supporting `validate()` and `describe()` (and later generation/plan workflows).
4. **Config selection:** Activate via `iac_provider: "terraform"` in the environment configuration file without changing the structure of `config/environments/*.yaml`.
5. **Independent tests:** Add Terraform-specific validation/plan tests under `tests/` without breaking or coupling to CDK synthesis tests.
