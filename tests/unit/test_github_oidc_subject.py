"""Unit tests for shared GitHub Actions OIDC trusted subject generation."""

from __future__ import annotations

import pytest

from aws_infrastructure_template.config.schema import GitHubActionsDeployConfig
from aws_infrastructure_template.providers.cdk.constructs.github_oidc_subject import (
    build_trusted_subject,
)

_OIDC_PROVIDER_ARN = "arn:aws:iam::111111111111:oidc-provider/token.actions.githubusercontent.com"
_REPOSITORY = "das-techno/fastapi-deployment-demo"
_OWNER_ID = "368289437"
_REPOSITORY_ID = "1518257784"


@pytest.mark.parametrize(
    ("overrides", "expected_subject"),
    [
        (
            {"branch": "develop"},
            "repo:das-techno/fastapi-deployment-demo:ref:refs/heads/develop",
        ),
        (
            {"owner_id": _OWNER_ID, "repository_id": _REPOSITORY_ID, "branch": "develop"},
            ("repo:das-techno@368289437/fastapi-deployment-demo@1518257784:ref:refs/heads/develop"),
        ),
        (
            {"github_environment": "production"},
            "repo:das-techno/fastapi-deployment-demo:environment:production",
        ),
        (
            {
                "owner_id": _OWNER_ID,
                "repository_id": _REPOSITORY_ID,
                "github_environment": "production",
            },
            ("repo:das-techno@368289437/fastapi-deployment-demo@1518257784:environment:production"),
        ),
    ],
)
def test_build_trusted_subject(
    overrides: dict[str, str],
    expected_subject: str,
) -> None:
    config = GitHubActionsDeployConfig(
        enabled=True,
        oidc_provider_arn=_OIDC_PROVIDER_ARN,
        repository=_REPOSITORY,
        **overrides,
    )
    assert build_trusted_subject(config) == expected_subject


@pytest.mark.parametrize(
    ("config_kwargs", "error_match"),
    [
        (
            {"repository": None, "branch": "develop"},
            "github_actions.repository is required",
        ),
        (
            {"repository": _REPOSITORY, "owner_id": _OWNER_ID, "branch": "develop"},
            "specified together",
        ),
        (
            {"repository": _REPOSITORY, "repository_id": _REPOSITORY_ID, "branch": "develop"},
            "specified together",
        ),
        (
            {"repository": _REPOSITORY, "branch": None, "github_environment": None},
            "branch or github_actions.github_environment is required",
        ),
    ],
)
def test_build_trusted_subject_rejects_invalid_config(
    config_kwargs: dict[str, object],
    error_match: str,
) -> None:
    # Bypass schema validator to exercise the helper's own guards directly.
    config = GitHubActionsDeployConfig.model_construct(
        enabled=True,
        oidc_provider_arn=_OIDC_PROVIDER_ARN,
        **config_kwargs,
    )
    with pytest.raises(ValueError, match=error_match):
        build_trusted_subject(config)
