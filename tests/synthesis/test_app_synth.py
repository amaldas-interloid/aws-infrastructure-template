"""End-to-end offline CDK cloud assembly synthesis tests using dummy accounts."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from aws_cdk.assertions import Template

from aws_infrastructure_template.config import InfrastructureConfig, load_config
from aws_infrastructure_template.contracts import InfraProvider
from aws_infrastructure_template.providers.cdk import CdkProvider, build_app
from tests.conftest import ENVIRONMENTS_DIR, make_config_dict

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


def _assert_alb_layout(template: Template, *, expected_security_groups: int = 1) -> None:
    template.resource_count_is("AWS::ElasticLoadBalancingV2::LoadBalancer", 1)
    template.resource_count_is("AWS::ElasticLoadBalancingV2::Listener", 1)
    template.resource_count_is("AWS::ElasticLoadBalancingV2::TargetGroup", 1)
    template.resource_count_is("AWS::EC2::SecurityGroup", expected_security_groups)
    template.has_resource_properties(
        "AWS::ElasticLoadBalancingV2::LoadBalancer",
        {
            "Scheme": "internet-facing",
            "Type": "application",
        },
    )
    template.has_resource_properties(
        "AWS::ElasticLoadBalancingV2::Listener",
        {
            "Port": 80,
            "Protocol": "HTTP",
        },
    )
    template.has_resource_properties(
        "AWS::ElasticLoadBalancingV2::TargetGroup",
        {
            "Port": 8000,
            "Protocol": "HTTP",
            "TargetType": "ip",
        },
    )


def _assert_no_alb_resources(template: Template, *, expected_security_groups: int = 0) -> None:
    template.resource_count_is("AWS::ElasticLoadBalancingV2::LoadBalancer", 0)
    template.resource_count_is("AWS::ElasticLoadBalancingV2::Listener", 0)
    template.resource_count_is("AWS::ElasticLoadBalancingV2::TargetGroup", 0)
    template.resource_count_is("AWS::EC2::SecurityGroup", expected_security_groups)


@pytest.mark.parametrize(
    ("env_name", "expected_account"),
    [
        ("development", "111111111111"),
        ("staging", "222222222222"),
        ("production", "333333333333"),
    ],
)
def test_environment_assembly_synthesizes_zero_aws_resources(
    env_name: str,
    expected_account: str,
    tmp_path: Path,
) -> None:
    config = load_config(ENVIRONMENTS_DIR / f"{env_name}.yaml")
    outdir = tmp_path / f"cdk-out-{env_name}"
    app = build_app(config, outdir=str(outdir))
    assembly = app.synth()

    expected_stacks = sorted(
        [
            f"sample-app-{env_name}-frontend",
            f"sample-app-{env_name}-backend",
            f"sample-app-{env_name}-database",
        ]
    )
    stack_artifacts = assembly.stacks
    assert sorted(stack.id for stack in stack_artifacts) == expected_stacks

    for artifact in stack_artifacts:
        assert artifact.environment.account == expected_account
        assert artifact.environment.region == "us-east-1"
        template = Template.from_json(artifact.template)
        if artifact.id == f"sample-app-{env_name}-backend":
            template.resource_count_is("AWS::ECR::Repository", 1)
            template.resource_count_is("AWS::ECS::Cluster", 1)
            template.resource_count_is("AWS::ECS::Service", 1)
            _assert_ecs_vpc_layout(template)
            _assert_alb_layout(template, expected_security_groups=2)
            template.has_resource_properties(
                "AWS::ECR::Repository",
                {
                    "ImageScanningConfiguration": {"ScanOnPush": True},
                    "ImageTagMutability": "IMMUTABLE",
                },
            )
        else:
            assert artifact.template.get("Resources", {}) == {}, (
                f"Stack {artifact.id} unexpectedly generated AWS resources: "
                f"{artifact.template.get('Resources')}"
            )


def test_only_enabled_components_produce_stacks(tmp_path: Path) -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "frontend": {"enabled": False},
                "database": {"enabled": False},
            }
        )
    )
    app = build_app(config, outdir=str(tmp_path / "backend-only"))
    assembly = app.synth()
    assert [stack.id for stack in assembly.stacks] == ["sample-app-development-backend"]
    backend_template = Template.from_json(assembly.stacks[0].template)
    backend_template.resource_count_is("AWS::ECR::Repository", 1)
    backend_template.resource_count_is("AWS::ECS::Cluster", 1)
    backend_template.resource_count_is("AWS::ECS::Service", 1)
    _assert_ecs_vpc_layout(backend_template)
    _assert_alb_layout(backend_template, expected_security_groups=2)
    backend_template.has_resource_properties(
        "AWS::ECR::Repository",
        {
            "ImageScanningConfiguration": {"ScanOnPush": True},
            "ImageTagMutability": "IMMUTABLE",
        },
    )


def test_full_app_synthesis_with_dockerhub_creates_no_ecr_repository(tmp_path: Path) -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(overrides={"registry": {"provider": "dockerhub"}})
    )
    app = build_app(config, outdir=str(tmp_path / "cdk-out-dockerhub"))
    assembly = app.synth()

    expected_stacks = sorted(
        [
            "sample-app-development-frontend",
            "sample-app-development-backend",
            "sample-app-development-database",
        ]
    )
    assert sorted(stack.id for stack in assembly.stacks) == expected_stacks

    for artifact in assembly.stacks:
        template = Template.from_json(artifact.template)
        template.resource_count_is("AWS::ECR::Repository", 0)
        if artifact.id == "sample-app-development-backend":
            template.resource_count_is("AWS::ECS::Cluster", 1)
            _assert_ecs_vpc_layout(template)
            _assert_alb_layout(template)
        else:
            template.resource_count_is("AWS::ECS::Cluster", 0)
            template.resource_count_is("AWS::EC2::VPC", 0)
            _assert_no_alb_resources(template)
            assert artifact.template.get("Resources", {}) == {}, (
                f"Stack {artifact.id} unexpectedly generated AWS resources: "
                f"{artifact.template.get('Resources')}"
            )


def test_full_app_synthesis_with_ecs_alb_disabled_creates_no_alb_resources(
    tmp_path: Path,
) -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "deployment": {
                    "provider": "ecs",
                    "ecs": {"enable_load_balancer": False},
                }
            }
        )
    )
    app = build_app(config, outdir=str(tmp_path / "cdk-out-ecs-no-alb"))
    assembly = app.synth()

    expected_stacks = sorted(
        [
            "sample-app-development-frontend",
            "sample-app-development-backend",
            "sample-app-development-database",
        ]
    )
    assert sorted(stack.id for stack in assembly.stacks) == expected_stacks

    for artifact in assembly.stacks:
        template = Template.from_json(artifact.template)
        if artifact.id == "sample-app-development-backend":
            template.resource_count_is("AWS::ECR::Repository", 1)
            template.resource_count_is("AWS::ECS::Cluster", 1)
            template.resource_count_is("AWS::ECS::Service", 1)
            _assert_ecs_vpc_layout(template)
            _assert_no_alb_resources(template, expected_security_groups=1)
        else:
            _assert_no_alb_resources(template)
            assert artifact.template.get("Resources", {}) == {}, (
                f"Stack {artifact.id} unexpectedly generated AWS resources: "
                f"{artifact.template.get('Resources')}"
            )


def test_full_app_synthesis_with_ec2_deployment_creates_no_ecs_or_alb_resources(
    tmp_path: Path,
) -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(overrides={"deployment": {"provider": "ec2"}})
    )
    app = build_app(config, outdir=str(tmp_path / "cdk-out-ec2"))
    assembly = app.synth()

    expected_stacks = sorted(
        [
            "sample-app-development-frontend",
            "sample-app-development-backend",
            "sample-app-development-database",
        ]
    )
    assert sorted(stack.id for stack in assembly.stacks) == expected_stacks

    for artifact in assembly.stacks:
        template = Template.from_json(artifact.template)
        template.resource_count_is("AWS::EC2::VPC", 0)
        template.resource_count_is("AWS::EC2::Subnet", 0)
        template.resource_count_is("AWS::EC2::InternetGateway", 0)
        template.resource_count_is("AWS::EC2::NatGateway", 0)
        template.resource_count_is("AWS::ECS::Cluster", 0)
        _assert_no_alb_resources(template)
        if artifact.id == "sample-app-development-backend":
            template.resource_count_is("AWS::ECR::Repository", 1)
            assert len(artifact.template.get("Resources", {})) == 1
        else:
            assert artifact.template.get("Resources", {}) == {}, (
                f"Stack {artifact.id} unexpectedly generated AWS resources: "
                f"{artifact.template.get('Resources')}"
            )


def test_full_app_synthesis_with_ec2_and_dockerhub_creates_no_aws_resources(
    tmp_path: Path,
) -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "deployment": {"provider": "ec2"},
                "registry": {"provider": "dockerhub"},
            }
        )
    )
    app = build_app(config, outdir=str(tmp_path / "cdk-out-ec2-dockerhub"))
    assembly = app.synth()

    expected_stacks = sorted(
        [
            "sample-app-development-frontend",
            "sample-app-development-backend",
            "sample-app-development-database",
        ]
    )
    assert sorted(stack.id for stack in assembly.stacks) == expected_stacks

    for artifact in assembly.stacks:
        template = Template.from_json(artifact.template)
        template.resource_count_is("AWS::EC2::VPC", 0)
        template.resource_count_is("AWS::EC2::Subnet", 0)
        template.resource_count_is("AWS::EC2::InternetGateway", 0)
        template.resource_count_is("AWS::EC2::NatGateway", 0)
        template.resource_count_is("AWS::ECS::Cluster", 0)
        template.resource_count_is("AWS::ECR::Repository", 0)
        _assert_no_alb_resources(template)
        assert artifact.template.get("Resources", {}) == {}, (
            f"Stack {artifact.id} unexpectedly generated AWS resources: "
            f"{artifact.template.get('Resources')}"
        )


def test_cdk_provider_conforms_to_protocol_and_rejects_terraform() -> None:
    provider = CdkProvider()
    assert isinstance(provider, InfraProvider)
    assert provider.name == "cdk"

    tf_config = InfrastructureConfig.model_validate(
        make_config_dict(overrides={"iac_provider": "terraform"})
    )
    with pytest.raises(ValueError, match="cannot handle iac_provider='terraform'"):
        build_app(tf_config)
