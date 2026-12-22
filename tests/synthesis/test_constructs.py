"""Isolated CDK construct synthesis tests verifying zero AWS resources."""

from __future__ import annotations

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

from aws_infrastructure_template.config import EcrConfig, InfrastructureConfig
from aws_infrastructure_template.providers.cdk.constructs import (
    BackendConstruct,
    DatabaseConstruct,
    EcrRepositoryConstruct,
    FrontendConstruct,
)

pytestmark = pytest.mark.synthesis


def _assert_zero_resources(stack: cdk.Stack) -> None:
    template_json = Template.from_stack(stack).to_json()
    assert template_json.get("Resources", {}) == {}


def test_frontend_construct_creates_no_aws_resources(dev_config: InfrastructureConfig) -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestFrontendConstructStack")
    construct = FrontendConstruct(
        stack,
        "Frontend",
        config=dev_config.frontend,
        environment=dev_config.environment,
    )

    assert construct.component_name == "frontend"
    metadata = [entry.data for entry in construct.node.metadata if entry.type == "scaffold_intent"]
    assert metadata and metadata[0]["resources_created"] == 0
    _assert_zero_resources(stack)


def test_backend_construct_creates_no_aws_resources(dev_config: InfrastructureConfig) -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestBackendConstructStack")
    construct = BackendConstruct(
        stack,
        "Backend",
        config=dev_config.backend,
        environment=dev_config.environment,
    )

    assert construct.component_name == "backend"
    metadata = [entry.data for entry in construct.node.metadata if entry.type == "scaffold_intent"]
    assert metadata and metadata[0]["resources_created"] == 0
    _assert_zero_resources(stack)


def test_database_construct_creates_no_aws_resources(prod_config: InfrastructureConfig) -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestDatabaseConstructStack")
    construct = DatabaseConstruct(
        stack,
        "Database",
        config=prod_config.database,
        environment=prod_config.environment,
    )

    assert construct.component_name == "database"
    metadata = [entry.data for entry in construct.node.metadata if entry.type == "scaffold_intent"]
    assert metadata and metadata[0]["resources_created"] == 0
    assert metadata[0]["multi_az"] is True
    _assert_zero_resources(stack)


def test_ecr_repository_construct_defaults() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestEcrConstructDefaultsStack")
    EcrRepositoryConstruct(stack, "Ecr", config=EcrConfig())

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECR::Repository", 1)
    template.has_resource_properties(
        "AWS::ECR::Repository",
        {
            "ImageScanningConfiguration": {"ScanOnPush": True},
            "ImageTagMutability": "IMMUTABLE",
            "RepositoryName": Match.absent(),
        },
    )


def test_ecr_repository_construct_scan_on_push_disabled() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestEcrConstructScanDisabledStack")
    EcrRepositoryConstruct(stack, "Ecr", config=EcrConfig(scan_on_push=False))

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECR::Repository", 1)
    template.has_resource_properties(
        "AWS::ECR::Repository",
        {
            "ImageScanningConfiguration": {"ScanOnPush": False},
            "ImageTagMutability": "IMMUTABLE",
            "RepositoryName": Match.absent(),
        },
    )


def test_ecr_repository_construct_mutable_tags() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestEcrConstructMutableTagsStack")
    EcrRepositoryConstruct(stack, "Ecr", config=EcrConfig(image_tag_mutability="MUTABLE"))

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECR::Repository", 1)
    template.has_resource_properties(
        "AWS::ECR::Repository",
        {
            "ImageScanningConfiguration": {"ScanOnPush": True},
            "ImageTagMutability": "MUTABLE",
            "RepositoryName": Match.absent(),
        },
    )
