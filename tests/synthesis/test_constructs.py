"""Isolated CDK construct synthesis tests verifying zero AWS resources."""

from __future__ import annotations

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Template

from aws_infrastructure_template.config import InfrastructureConfig
from aws_infrastructure_template.providers.cdk.constructs import (
    BackendConstruct,
    DatabaseConstruct,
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
