"""Independent CDK stack synthesis tests verifying metadata, tags, and zero AWS resources."""

from __future__ import annotations

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Template

from aws_infrastructure_template.config import InfrastructureConfig
from aws_infrastructure_template.contracts import CONTRACT_VERSION
from aws_infrastructure_template.providers.cdk.stacks import (
    BackendStack,
    BaseInfraStack,
    DatabaseStack,
    FrontendStack,
)

pytestmark = pytest.mark.synthesis


@pytest.mark.parametrize(
    ("stack_cls", "component"),
    [
        (FrontendStack, "frontend"),
        (BackendStack, "backend"),
        (DatabaseStack, "database"),
    ],
)
def test_each_stack_synthesizes_independently_with_zero_resources(
    dev_config: InfrastructureConfig,
    stack_cls: type[BaseInfraStack],
    component: str,
) -> None:
    app = cdk.App()
    stack = stack_cls(app, config=dev_config)

    assert stack.stack_name == f"sample-app-development-{component}"
    assert stack.account == "111111111111"
    assert stack.region == "us-east-1"
    assert stack.termination_protection is False

    template_json = Template.from_stack(stack).to_json()
    assert template_json.get("Resources", {}) == {}
    metadata = template_json["Metadata"]["aws-infrastructure-template"]
    assert metadata["component"] == component
    assert metadata["contract_version"] == CONTRACT_VERSION
    assert metadata["phase"] == "scaffold-zero-resources"


def test_production_stack_enables_termination_protection_and_tags(
    prod_config: InfrastructureConfig,
) -> None:
    app = cdk.App()
    stack = DatabaseStack(app, config=prod_config)

    assert stack.stack_name == "sample-app-production-database"
    assert stack.account == "333333333333"
    assert stack.termination_protection is True
    assert stack.tags.tag_values()["Environment"] == "production"
    assert stack.tags.tag_values()["ManagedBy"] == "aws-infrastructure-template"
    assert stack.tags.tag_values()["Owner"] == "platform-team"

    template_json = Template.from_stack(stack).to_json()
    assert template_json.get("Resources", {}) == {}
