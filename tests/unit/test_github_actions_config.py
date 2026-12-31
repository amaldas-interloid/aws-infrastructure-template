"""Unit tests for optional GitHub Actions ECS deployment configuration."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from aws_infrastructure_template.config import InfrastructureConfig
from tests.conftest import make_config_dict

_VALID_OIDC_PROVIDER_ARN = (
    "arn:aws:iam::111111111111:oidc-provider/token.actions.githubusercontent.com"
)
_VALID_REPOSITORY = "example-org/example-repo"


def test_github_actions_config_defaults_to_disabled() -> None:
    config = InfrastructureConfig.model_validate(make_config_dict())
    assert config.github_actions.enabled is False
    assert config.github_actions.oidc_provider_arn is None
    assert config.github_actions.repository is None
    assert config.github_actions.owner_id is None
    assert config.github_actions.repository_id is None
    assert config.github_actions.branch is None
    assert config.github_actions.github_environment is None


def test_github_actions_config_accepts_branch_subject() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "github_actions": {
                    "enabled": True,
                    "oidc_provider_arn": _VALID_OIDC_PROVIDER_ARN,
                    "repository": _VALID_REPOSITORY,
                    "branch": "example-branch",
                }
            }
        )
    )
    assert config.github_actions.enabled is True
    assert config.github_actions.oidc_provider_arn == _VALID_OIDC_PROVIDER_ARN
    assert config.github_actions.repository == _VALID_REPOSITORY
    assert config.github_actions.branch == "example-branch"
    assert config.github_actions.github_environment is None


def test_github_actions_config_accepts_environment_subject() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "github_actions": {
                    "enabled": True,
                    "oidc_provider_arn": _VALID_OIDC_PROVIDER_ARN,
                    "repository": _VALID_REPOSITORY,
                    "github_environment": "example-env",
                }
            }
        )
    )
    assert config.github_actions.enabled is True
    assert config.github_actions.branch is None
    assert config.github_actions.github_environment == "example-env"


def test_github_actions_config_accepts_branch_with_slash() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "github_actions": {
                    "enabled": True,
                    "oidc_provider_arn": _VALID_OIDC_PROVIDER_ARN,
                    "repository": _VALID_REPOSITORY,
                    "branch": "release/v1",
                }
            }
        )
    )
    assert config.github_actions.branch == "release/v1"


@pytest.mark.parametrize(
    "overrides",
    [
        {"enabled": True},
        {
            "enabled": True,
            "repository": _VALID_REPOSITORY,
            "branch": "example-branch",
        },
        {
            "enabled": True,
            "oidc_provider_arn": _VALID_OIDC_PROVIDER_ARN,
            "branch": "example-branch",
        },
        {
            "enabled": True,
            "oidc_provider_arn": _VALID_OIDC_PROVIDER_ARN,
            "repository": _VALID_REPOSITORY,
        },
    ],
)
def test_github_actions_enabled_requires_required_fields(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match=r"github_actions\.enabled=true requires"):
        InfrastructureConfig.model_validate(
            make_config_dict(overrides={"github_actions": overrides})
        )


def test_github_actions_rejects_both_branch_and_environment() -> None:
    with pytest.raises(ValidationError, match="mutually exclusive"):
        InfrastructureConfig.model_validate(
            make_config_dict(
                overrides={
                    "github_actions": {
                        "enabled": True,
                        "oidc_provider_arn": _VALID_OIDC_PROVIDER_ARN,
                        "repository": _VALID_REPOSITORY,
                        "branch": "example-branch",
                        "github_environment": "example-env",
                    }
                }
            )
        )


@pytest.mark.parametrize(
    "bad_arn",
    [
        "arn:aws:iam::111111111111:role/some-role",
        "arn:aws:iam::111111111111:oidc-provider/other.example.com",
        "arn:aws:iam::12345:oidc-provider/token.actions.githubusercontent.com",
        "https://token.actions.githubusercontent.com",
        "",
    ],
)
def test_github_actions_rejects_invalid_oidc_provider_arn(bad_arn: str) -> None:
    with pytest.raises(ValidationError, match="oidc_provider_arn"):
        InfrastructureConfig.model_validate(
            make_config_dict(
                overrides={
                    "github_actions": {
                        "enabled": False,
                        "oidc_provider_arn": bad_arn,
                    }
                }
            )
        )


@pytest.mark.parametrize(
    "bad_repo",
    [
        "only-repo",
        "org/repo/extra",
        "-org/repo",
        "org/.",
        "org/..",
        "org/*",
        "org/repo:bad",
        "org/repo name",
        "",
    ],
)
def test_github_actions_rejects_invalid_repository(bad_repo: str) -> None:
    with pytest.raises(ValidationError, match="repository"):
        InfrastructureConfig.model_validate(
            make_config_dict(
                overrides={
                    "github_actions": {
                        "enabled": False,
                        "repository": bad_repo,
                    }
                }
            )
        )


@pytest.mark.parametrize(
    "bad_branch",
    [
        "",
        "refs/heads/example-branch",
        "/leading-slash",
        "trailing-slash/",
        "contains..dots",
        "wild*",
        "with:colon",
        "with space",
        "has?question",
    ],
)
def test_github_actions_rejects_invalid_branch(bad_branch: str) -> None:
    with pytest.raises(ValidationError, match="branch"):
        InfrastructureConfig.model_validate(
            make_config_dict(
                overrides={
                    "github_actions": {
                        "enabled": False,
                        "branch": bad_branch,
                    }
                }
            )
        )


@pytest.mark.parametrize(
    "bad_env",
    [
        "",
        "wild*",
        "with:colon",
        "with space",
        "has?question",
    ],
)
def test_github_actions_rejects_invalid_github_environment(bad_env: str) -> None:
    with pytest.raises(ValidationError, match="github_environment"):
        InfrastructureConfig.model_validate(
            make_config_dict(
                overrides={
                    "github_actions": {
                        "enabled": False,
                        "github_environment": bad_env,
                    }
                }
            )
        )


def test_github_actions_config_accepts_paired_immutable_ids() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "github_actions": {
                    "enabled": True,
                    "oidc_provider_arn": _VALID_OIDC_PROVIDER_ARN,
                    "repository": _VALID_REPOSITORY,
                    "owner_id": "368289437",
                    "repository_id": "1518257784",
                    "branch": "develop",
                }
            }
        )
    )
    assert config.github_actions.owner_id == "368289437"
    assert config.github_actions.repository_id == "1518257784"


@pytest.mark.parametrize(
    "id_overrides",
    [
        {"owner_id": "368289437"},
        {"repository_id": "1518257784"},
    ],
)
def test_github_actions_rejects_partial_immutable_ids(id_overrides: dict[str, str]) -> None:
    with pytest.raises(ValidationError, match="specified together"):
        InfrastructureConfig.model_validate(
            make_config_dict(
                overrides={
                    "github_actions": {
                        "enabled": True,
                        "oidc_provider_arn": _VALID_OIDC_PROVIDER_ARN,
                        "repository": _VALID_REPOSITORY,
                        "branch": "develop",
                        **id_overrides,
                    }
                }
            )
        )


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "abc",
        "368289437a",
        "368-289",
        "368 289",
        "368*",
    ],
)
def test_github_actions_rejects_non_numeric_owner_id(bad_id: str) -> None:
    with pytest.raises(ValidationError, match="owner_id"):
        InfrastructureConfig.model_validate(
            make_config_dict(
                overrides={
                    "github_actions": {
                        "enabled": False,
                        "owner_id": bad_id,
                        "repository_id": "1518257784",
                    }
                }
            )
        )


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "abc",
        "1518257784a",
        "151-825",
        "151 825",
        "151*",
    ],
)
def test_github_actions_rejects_non_numeric_repository_id(bad_id: str) -> None:
    with pytest.raises(ValidationError, match="repository_id"):
        InfrastructureConfig.model_validate(
            make_config_dict(
                overrides={
                    "github_actions": {
                        "enabled": False,
                        "owner_id": "368289437",
                        "repository_id": bad_id,
                    }
                }
            )
        )
