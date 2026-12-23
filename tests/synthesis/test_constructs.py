"""Isolated CDK construct synthesis tests verifying zero AWS resources."""

from __future__ import annotations

import json

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

from aws_infrastructure_template.config import EcrConfig, InfrastructureConfig
from aws_infrastructure_template.providers.cdk.constructs import (
    AlbConstruct,
    BackendConstruct,
    DatabaseConstruct,
    EcrRepositoryConstruct,
    EcsClusterConstruct,
    FrontendConstruct,
    VpcConstruct,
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


def test_ecs_cluster_construct_creates_single_cluster_only() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestEcsClusterConstructStack")
    construct = EcsClusterConstruct(stack, "Ecs")

    assert construct.cluster is not None
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECS::Cluster", 1)
    template.has_resource_properties(
        "AWS::ECS::Cluster",
        {
            "ClusterName": Match.absent(),
        },
    )
    resources = template.to_json().get("Resources", {})
    assert len(resources) == 1


def test_vpc_construct_creates_two_az_public_and_private_vpc() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestVpcConstructStack")
    construct = VpcConstruct(stack, "Vpc")

    assert construct.vpc is not None
    assert len(construct.vpc.public_subnets) == 2
    assert len(construct.vpc.private_subnets) == 2
    assert len(construct.vpc.isolated_subnets) == 0

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::EC2::VPC", 1)
    template.resource_count_is("AWS::EC2::Subnet", 4)
    template.resource_count_is("AWS::EC2::InternetGateway", 1)
    template.resource_count_is("AWS::EC2::VPCGatewayAttachment", 1)
    template.resource_count_is("AWS::EC2::NatGateway", 1)
    template.resource_count_is("AWS::ECS::Service", 0)
    template.resource_count_is("AWS::ElasticLoadBalancingV2::LoadBalancer", 0)
    template.resource_count_is("AWS::EC2::SecurityGroup", 0)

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


def test_alb_construct_creates_internet_facing_alb_with_defaults() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestAlbConstructStack")
    vpc_construct = VpcConstruct(stack, "Vpc")
    alb_construct = AlbConstruct(stack, "Alb", vpc=vpc_construct.vpc)

    assert alb_construct.load_balancer is not None
    assert alb_construct.security_group is not None
    assert alb_construct.listener is not None
    assert alb_construct.target_group is not None

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ElasticLoadBalancingV2::LoadBalancer", 1)
    template.resource_count_is("AWS::EC2::SecurityGroup", 1)
    template.resource_count_is("AWS::ElasticLoadBalancingV2::Listener", 1)
    template.resource_count_is("AWS::ElasticLoadBalancingV2::TargetGroup", 1)
    template.resource_count_is("AWS::EC2::VPC", 1)
    template.resource_count_is("AWS::EC2::NatGateway", 1)
    template.resource_count_is("AWS::ECS::Cluster", 0)
    template.resource_count_is("AWS::ECS::Service", 0)
    template.resource_count_is("AWS::ECS::TaskDefinition", 0)

    resources = template.to_json().get("Resources", {})

    public_subnet_ids = {
        logical_id
        for logical_id, res in resources.items()
        if res["Type"] == "AWS::EC2::Subnet"
        and res["Properties"].get("MapPublicIpOnLaunch") is True
    }
    assert len(public_subnet_ids) == 2

    sg_ids = [
        logical_id
        for logical_id, res in resources.items()
        if res["Type"] == "AWS::EC2::SecurityGroup"
    ]
    tg_ids = [
        logical_id
        for logical_id, res in resources.items()
        if res["Type"] == "AWS::ElasticLoadBalancingV2::TargetGroup"
    ]
    alb_ids = [
        logical_id
        for logical_id, res in resources.items()
        if res["Type"] == "AWS::ElasticLoadBalancingV2::LoadBalancer"
    ]
    assert len(sg_ids) == 1
    assert len(tg_ids) == 1
    assert len(alb_ids) == 1

    template.has_resource_properties(
        "AWS::ElasticLoadBalancingV2::LoadBalancer",
        {
            "Scheme": "internet-facing",
            "Type": "application",
            "SecurityGroups": [{"Fn::GetAtt": [sg_ids[0], "GroupId"]}],
            "Subnets": Match.array_equals([{"Ref": subnet_id} for subnet_id in public_subnet_ids]),
        },
    )

    template.has_resource_properties(
        "AWS::EC2::SecurityGroup",
        {
            "SecurityGroupIngress": [
                {
                    "CidrIp": "0.0.0.0/0",
                    "Description": "Allow inbound HTTP traffic",
                    "FromPort": 80,
                    "IpProtocol": "tcp",
                    "ToPort": 80,
                }
            ],
        },
    )

    template.has_resource_properties(
        "AWS::ElasticLoadBalancingV2::TargetGroup",
        {
            "Port": 8000,
            "Protocol": "HTTP",
            "TargetType": "ip",
            "Targets": Match.absent(),
        },
    )

    template.has_resource_properties(
        "AWS::ElasticLoadBalancingV2::Listener",
        {
            "LoadBalancerArn": {"Ref": alb_ids[0]},
            "Port": 80,
            "Protocol": "HTTP",
            "DefaultActions": [
                {
                    "Type": "forward",
                    "TargetGroupArn": {"Ref": tg_ids[0]},
                }
            ],
        },
    )


def test_alb_construct_allows_target_port_override() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestAlbConstructCustomPortStack")
    vpc_construct = VpcConstruct(stack, "Vpc")
    AlbConstruct(stack, "Alb", vpc=vpc_construct.vpc, target_port=8080)

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ElasticLoadBalancingV2::TargetGroup", 1)
    template.has_resource_properties(
        "AWS::ElasticLoadBalancingV2::TargetGroup",
        {
            "Port": 8080,
            "Protocol": "HTTP",
            "TargetType": "ip",
            "Targets": Match.absent(),
        },
    )
