"""Shared GitHub Actions OIDC trusted subject claim builder."""

from __future__ import annotations

from aws_infrastructure_template.config.schema import GitHubActionsDeployConfig


def build_trusted_subject(config: GitHubActionsDeployConfig) -> str:
    """Build the exact GitHub Actions OIDC subject claim for an IAM trust policy."""
    if config.repository is None:
        raise ValueError("github_actions.repository is required to build the OIDC trust policy.")
    if (config.owner_id is None) != (config.repository_id is None):
        raise ValueError(
            "github_actions.owner_id and github_actions.repository_id must be specified together."
        )

    if config.owner_id is not None and config.repository_id is not None:
        owner, repo_name = config.repository.split("/", maxsplit=1)
        repository_claim = f"{owner}@{config.owner_id}/{repo_name}@{config.repository_id}"
    else:
        repository_claim = config.repository

    if config.branch is not None:
        return f"repo:{repository_claim}:ref:refs/heads/{config.branch}"
    if config.github_environment is not None:
        return f"repo:{repository_claim}:environment:{config.github_environment}"

    raise ValueError(
        "Either github_actions.branch or github_actions.github_environment is required "
        "to build the OIDC trust policy."
    )
