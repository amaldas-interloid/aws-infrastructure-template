"""Independent CDK stack synthesis tests verifying metadata, tags, and zero AWS resources."""

from __future__ import annotations

import json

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
from tests.conftest import make_config_dict

pytestmark = pytest.mark.synthesis


def _assert_ecs_vpc_layout(template: Template) -> None:
    template.resource_count_is("AWS::EC2::VPC", 1)
    template.resource_count_is("AWS::EC2::Subnet", 4)
    template.resource_count_is("AWS::EC2::InternetGateway", 1)
    template.resource_count_is("AWS::EC2::VPCGatewayAttachment", 1)
    template.resource_count_is("AWS::EC2::NatGateway", 1)

    resources = template.to_json().get("Resources", {})
    igw_ids = [
        logical_id
        for logical_id, res in resources.items()
        if res["Type"] == "AWS::EC2::InternetGateway"
    ]
    nat_ids = [
        logical_id for logical_id, res in resources.items() if res["Type"] == "AWS::EC2::NatGateway"
    ]
    assert len(igw_ids) == 1
    assert len(nat_ids) == 1
    igw_ref = {"Ref": igw_ids[0]}
    nat_ref = {"Ref": nat_ids[0]}

    subnets = {
        logical_id: res
        for logical_id, res in resources.items()
        if res["Type"] == "AWS::EC2::Subnet"
    }
    public_subnets = {
        logical_id: res
        for logical_id, res in subnets.items()
        if res["Properties"].get("MapPublicIpOnLaunch") is True
    }
    private_subnets = {
        logical_id: res
        for logical_id, res in subnets.items()
        if res["Properties"].get("MapPublicIpOnLaunch") is False
    }
    assert len(public_subnets) == 2
    assert len(private_subnets) == 2

    public_azs = {
        json.dumps(res["Properties"]["AvailabilityZone"], sort_keys=True)
        for res in public_subnets.values()
    }
    private_azs = {
        json.dumps(res["Properties"]["AvailabilityZone"], sort_keys=True)
        for res in private_subnets.values()
    }
    assert len(public_azs) == 2
    assert len(private_azs) == 2
    assert public_azs == private_azs

    subnet_to_route_table = {
        res["Properties"]["SubnetId"]["Ref"]: res["Properties"]["RouteTableId"]["Ref"]
        for res in resources.values()
        if res["Type"] == "AWS::EC2::SubnetRouteTableAssociation"
    }
    routes_by_rt: dict[str, list[dict[str, object]]] = {}
    for res in resources.values():
        if res["Type"] == "AWS::EC2::Route":
            rt_id = res["Properties"]["RouteTableId"]["Ref"]
            routes_by_rt.setdefault(rt_id, []).append(res["Properties"])

    for subnet_id in public_subnets:
        rt_id = subnet_to_route_table[subnet_id]
        default_routes = [
            route
            for route in routes_by_rt.get(rt_id, [])
            if route.get("DestinationCidrBlock") == "0.0.0.0/0"
        ]
        assert len(default_routes) == 1
        assert default_routes[0].get("GatewayId") == igw_ref
        assert "NatGatewayId" not in default_routes[0]

    for subnet_id in private_subnets:
        rt_id = subnet_to_route_table[subnet_id]
        default_routes = [
            route
            for route in routes_by_rt.get(rt_id, [])
            if route.get("DestinationCidrBlock") == "0.0.0.0/0"
        ]
        assert len(default_routes) == 1
        assert default_routes[0].get("NatGatewayId") == nat_ref
        assert "GatewayId" not in default_routes[0]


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

    template = Template.from_stack(stack)
    template_json = template.to_json()
    if stack_cls is BackendStack:
        template.resource_count_is("AWS::ECR::Repository", 1)
        template.resource_count_is("AWS::ECS::Cluster", 1)
        _assert_ecs_vpc_layout(template)
    else:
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


def test_backend_stack_with_ecr_registry() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(overrides={"registry": {"provider": "ecr"}})
    )
    app = cdk.App()
    stack = BackendStack(app, config=config)

    assert stack.ecr is not None
    assert stack.vpc is not None
    assert stack.ecs is not None
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECR::Repository", 1)
    template.resource_count_is("AWS::ECS::Cluster", 1)
    _assert_ecs_vpc_layout(template)
    template.has_resource_properties(
        "AWS::ECR::Repository",
        {
            "ImageScanningConfiguration": {"ScanOnPush": True},
            "ImageTagMutability": "IMMUTABLE",
        },
    )


def test_backend_stack_with_dockerhub_registry() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(overrides={"registry": {"provider": "dockerhub"}})
    )
    app = cdk.App()
    stack = BackendStack(app, config=config)

    assert stack.ecr is None
    assert stack.vpc is not None
    assert stack.ecs is not None
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECR::Repository", 0)
    template.resource_count_is("AWS::ECS::Cluster", 1)
    _assert_ecs_vpc_layout(template)


def test_backend_stack_with_ec2_deployment() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(overrides={"deployment": {"provider": "ec2"}})
    )
    app = cdk.App()
    stack = BackendStack(app, config=config)

    assert stack.vpc is None
    assert stack.ecs is None
    assert stack.ecr is not None
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::EC2::VPC", 0)
    template.resource_count_is("AWS::EC2::Subnet", 0)
    template.resource_count_is("AWS::EC2::InternetGateway", 0)
    template.resource_count_is("AWS::EC2::NatGateway", 0)
    template.resource_count_is("AWS::ECS::Cluster", 0)
    template.resource_count_is("AWS::ECR::Repository", 1)
    assert len(template.to_json().get("Resources", {})) == 1


def test_backend_stack_with_ec2_deployment_and_dockerhub_registry() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "deployment": {"provider": "ec2"},
                "registry": {"provider": "dockerhub"},
            }
        )
    )
    app = cdk.App()
    stack = BackendStack(app, config=config)

    assert stack.vpc is None
    assert stack.ecs is None
    assert stack.ecr is None
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::EC2::VPC", 0)
    template.resource_count_is("AWS::ECS::Cluster", 0)
    template.resource_count_is("AWS::ECR::Repository", 0)
    assert template.to_json().get("Resources", {}) == {}
