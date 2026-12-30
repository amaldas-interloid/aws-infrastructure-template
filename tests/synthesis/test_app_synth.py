"""End-to-end offline CDK cloud assembly synthesis tests using dummy accounts."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from aws_cdk.assertions import Match, Template

from aws_infrastructure_template.config import (
    CDK_DEFAULT_ACCOUNT_ENV,
    CDK_DEFAULT_REGION_ENV,
    InfrastructureConfig,
)
from aws_infrastructure_template.contracts import InfraProvider
from aws_infrastructure_template.providers.cdk import CdkProvider, build_app
from tests.conftest import make_config_dict

pytestmark = pytest.mark.synthesis


def _assert_shared_vpc_layout(
    template: Template,
    *,
    expected_cidr: str = "10.0.0.0/16",
    expected_nat_gateways: int = 1,
) -> None:
    template.resource_count_is("AWS::EC2::VPC", 1)
    template.resource_count_is("AWS::EC2::Subnet", 6)
    template.resource_count_is("AWS::EC2::InternetGateway", 1)
    template.resource_count_is("AWS::EC2::VPCGatewayAttachment", 1)
    template.resource_count_is("AWS::EC2::NatGateway", expected_nat_gateways)
    template.has_resource_properties("AWS::EC2::VPC", {"CidrBlock": expected_cidr})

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
    assert len(nat_ids) == expected_nat_gateways
    igw_ref = {"Ref": igw_ids[0]}
    nat_refs = [{"Ref": nat_id} for nat_id in nat_ids]

    subnets = {
        logical_id: res
        for logical_id, res in resources.items()
        if res["Type"] == "AWS::EC2::Subnet"
    }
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

    public_subnets: dict[str, dict[str, object]] = {}
    private_subnets: dict[str, dict[str, object]] = {}
    isolated_subnets: dict[str, dict[str, object]] = {}
    for subnet_id, res in subnets.items():
        rt_id = subnet_to_route_table[subnet_id]
        default_routes = [
            route
            for route in routes_by_rt.get(rt_id, [])
            if route.get("DestinationCidrBlock") == "0.0.0.0/0"
        ]
        if res["Properties"].get("MapPublicIpOnLaunch") is True:
            public_subnets[subnet_id] = res
            assert len(default_routes) == 1
            assert default_routes[0].get("GatewayId") == igw_ref
            assert "NatGatewayId" not in default_routes[0]
        elif default_routes:
            private_subnets[subnet_id] = res
            assert len(default_routes) == 1
            assert default_routes[0].get("NatGatewayId") in nat_refs
            assert "GatewayId" not in default_routes[0]
        else:
            isolated_subnets[subnet_id] = res

    assert len(public_subnets) == 2
    assert len(private_subnets) == 2
    assert len(isolated_subnets) == 2

    public_azs = {
        json.dumps(res["Properties"]["AvailabilityZone"], sort_keys=True)
        for res in public_subnets.values()
    }
    private_azs = {
        json.dumps(res["Properties"]["AvailabilityZone"], sort_keys=True)
        for res in private_subnets.values()
    }
    isolated_azs = {
        json.dumps(res["Properties"]["AvailabilityZone"], sort_keys=True)
        for res in isolated_subnets.values()
    }
    assert len(public_azs) == 2
    assert public_azs == private_azs == isolated_azs


def _assert_no_vpc_resources(template: Template) -> None:
    template.resource_count_is("AWS::EC2::VPC", 0)
    template.resource_count_is("AWS::EC2::Subnet", 0)
    template.resource_count_is("AWS::EC2::InternetGateway", 0)
    template.resource_count_is("AWS::EC2::NatGateway", 0)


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


def _total_vpc_count(assembly: object) -> int:
    count = 0
    for artifact in assembly.stacks:  # type: ignore[attr-defined]
        for res in artifact.template.get("Resources", {}).values():
            if res.get("Type") == "AWS::EC2::VPC":
                count += 1
    return count


@pytest.mark.parametrize(
    ("env_name", "expected_account", "expected_region", "expected_nat_gateways"),
    [
        ("development", "111111111111", "us-east-1", 1),
        ("staging", "222222222222", "eu-west-1", 1),
        ("production", "333333333333", "ap-south-1", 2),
    ],
)
def test_environment_assembly_shares_single_vpc_across_stacks(
    env_name: str,
    expected_account: str,
    expected_region: str,
    expected_nat_gateways: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(CDK_DEFAULT_ACCOUNT_ENV, expected_account)
    monkeypatch.setenv(CDK_DEFAULT_REGION_ENV, expected_region)
    overrides: dict[str, object] = {}
    if env_name == "development":
        overrides = {
            "frontend": {"enabled": False},
            "database": {"provider": "external"},
            "deployment": {
                "provider": "ecs",
                "ecs": {
                    "launch_type": "FARGATE",
                    "enable_load_balancer": True,
                    "desired_count": 0,
                },
            },
        }
    config_data = make_config_dict(environment=env_name, overrides=overrides)
    config_data.pop("aws")
    config = InfrastructureConfig.model_validate(config_data)
    outdir = tmp_path / f"cdk-out-{env_name}"
    app = build_app(config, outdir=str(outdir))
    assembly = app.synth()

    expected_stack_names = [
        f"sample-app-{env_name}-network",
        f"sample-app-{env_name}-backend",
    ]
    if config.database.enabled and config.database.provider == "rds":
        expected_stack_names.append(f"sample-app-{env_name}-database")

    if env_name != "development":
        expected_stack_names.append(f"sample-app-{env_name}-frontend")
    expected_stacks = sorted(expected_stack_names)
    stack_artifacts = assembly.stacks
    assert sorted(stack.id for stack in stack_artifacts) == expected_stacks
    assert _total_vpc_count(assembly) == 1

    network_node = app.node.find_child(f"sample-app-{env_name}-network")
    backend_node = app.node.find_child(f"sample-app-{env_name}-backend")

    if config.database.enabled and config.database.provider == "rds":
        database_node = app.node.find_child(f"sample-app-{env_name}-database")

        assert database_node.vpc is network_node.vpc  # type: ignore[attr-defined]
        assert network_node in database_node.dependencies  # type: ignore[attr-defined]
        assert database_node not in network_node.dependencies  # type: ignore[attr-defined]
        assert database_node in backend_node.dependencies  # type: ignore[attr-defined]
        assert backend_node not in database_node.dependencies  # type: ignore[attr-defined]
    assert backend_node.vpc is network_node.vpc  # type: ignore[attr-defined]
    assert network_node.backend_security_group is not None  # type: ignore[attr-defined]
    assert backend_node.service.security_group is network_node.backend_security_group  # type: ignore[attr-defined]
    assert network_node in backend_node.dependencies  # type: ignore[attr-defined]
    assert backend_node not in network_node.dependencies  # type: ignore[attr-defined] 

    for artifact in stack_artifacts:
        assert artifact.environment.account == expected_account
        assert artifact.environment.region == expected_region
        template = Template.from_json(artifact.template)
        if artifact.id == f"sample-app-{env_name}-network":
            _assert_shared_vpc_layout(template, expected_nat_gateways=expected_nat_gateways)
            template.resource_count_is("AWS::EC2::SecurityGroup", 1)
            template.resource_count_is("AWS::EC2::SecurityGroupIngress", 0)
        elif artifact.id == f"sample-app-{env_name}-backend":
            _assert_no_vpc_resources(template)
            template.resource_count_is("AWS::ECR::Repository", 1)
            template.resource_count_is("AWS::ECS::Cluster", 1)
            template.resource_count_is("AWS::ECS::Service", 1)
            template.has_resource_properties(
                "AWS::ECS::Service",
                {"DesiredCount": 0 if env_name == "development" else 1},
            )
            _assert_alb_layout(template, expected_security_groups=1)
            template.resource_count_is("AWS::EC2::SecurityGroupIngress", 1)
            template.has_resource_properties(
                "AWS::EC2::SecurityGroupIngress",
                {
                    "IpProtocol": "tcp",
                    "FromPort": 8000,
                    "ToPort": 8000,
                    "GroupId": {
                        "Fn::ImportValue": Match.string_like_regexp("BackendSecurityGroup")
                    },
                    "CidrIp": Match.absent(),
                },
            )
            template.has_resource_properties(
                "AWS::ECR::Repository",
                {
                    "ImageScanningConfiguration": {"ScanOnPush": True},
                    "ImageTagMutability": "IMMUTABLE",
                },
            )
        elif artifact.id == f"sample-app-{env_name}-database":
            _assert_no_vpc_resources(template)
            if env_name == "development":
                assert artifact.template.get("Resources", {}) == {}, (
                    f"External database stack {artifact.id} unexpectedly generated AWS resources: "
                    f"{artifact.template.get('Resources')}"
                )
                continue
            template.resource_count_is("AWS::RDS::DBInstance", 1)
            template.resource_count_is("AWS::RDS::DBSubnetGroup", 1)
            template.resource_count_is("AWS::SecretsManager::Secret", 1)
            template.resource_count_is("AWS::SecretsManager::SecretTargetAttachment", 1)
            template.resource_count_is("AWS::KMS::Key", 0)
            template.resource_count_is("AWS::EC2::SecurityGroup", 1)
            template.resource_count_is("AWS::EC2::SecurityGroupIngress", 1)
            template.has_resource_properties(
                "AWS::RDS::DBInstance",
                {
                    "Engine": "postgres",
                    "EngineVersion": "16",
                    "DBName": "appdb",
                    "Port": "5432",
                    "StorageType": "gp3",
                    "StorageEncrypted": True,
                    "PubliclyAccessible": False,
                    "MultiAZ": env_name == "production",
                    "DeletionProtection": env_name == "production",
                    "KmsKeyId": Match.absent(),
                },
            )
            template.has_resource_properties(
                "AWS::EC2::SecurityGroupIngress",
                {
                    "IpProtocol": "tcp",
                    "FromPort": 5432,
                    "ToPort": 5432,
                    "SourceSecurityGroupId": {
                        "Fn::ImportValue": Match.string_like_regexp("BackendSecurityGroup")
                    },
                    "CidrIp": Match.absent(),
                },
            )
            resources = artifact.template.get("Resources", {})
            subnet_group_res = next(
                res for res in resources.values() if res["Type"] == "AWS::RDS::DBSubnetGroup"
            )
            for subnet_ref in subnet_group_res["Properties"]["SubnetIds"]:
                assert "Isolated" in json.dumps(subnet_ref)
                assert "Private" not in json.dumps(subnet_ref)
                assert "Public" not in json.dumps(subnet_ref)
            outputs = artifact.template.get("Outputs", {})
            assert "DatabaseEndpoint" in outputs
            assert "DatabaseSecretArn" in outputs

            db_instance_res = next(
                res for res in resources.values() if res["Type"] == "AWS::RDS::DBInstance"
            )
            secret_res = next(
                res for res in resources.values() if res["Type"] == "AWS::SecretsManager::Secret"
            )
            attachment_res = next(
                res
                for res in resources.values()
                if res["Type"] == "AWS::SecretsManager::SecretTargetAttachment"
            )
            db_sg_res = next(
                res for res in resources.values() if res["Type"] == "AWS::EC2::SecurityGroup"
            )
            db_ingress_res = next(
                res for res in resources.values() if res["Type"] == "AWS::EC2::SecurityGroupIngress"
            )
            if env_name == "production":
                assert db_instance_res["DeletionPolicy"] == "Retain"
                assert db_instance_res["UpdateReplacePolicy"] == "Retain"
                assert secret_res["DeletionPolicy"] == "Retain"
                assert secret_res["UpdateReplacePolicy"] == "Retain"
                assert db_sg_res["DeletionPolicy"] == "Retain"
                assert db_sg_res["UpdateReplacePolicy"] == "Retain"
                assert db_ingress_res["DeletionPolicy"] == "Retain"
                assert db_ingress_res["UpdateReplacePolicy"] == "Retain"
            else:
                assert db_instance_res["DeletionPolicy"] == "Delete"
                assert db_instance_res["UpdateReplacePolicy"] == "Delete"
                assert secret_res["DeletionPolicy"] == "Delete"
                assert secret_res["UpdateReplacePolicy"] == "Delete"
                assert "DeletionPolicy" not in db_sg_res
                assert "UpdateReplacePolicy" not in db_sg_res
                assert "DeletionPolicy" not in db_ingress_res
                assert "UpdateReplacePolicy" not in db_ingress_res
            # SecretTargetAttachment stays at CloudFormation default Delete in all envs.
            assert "DeletionPolicy" not in attachment_res
            assert "UpdateReplacePolicy" not in attachment_res
        else:
            _assert_no_vpc_resources(template)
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
    assert sorted(stack.id for stack in assembly.stacks) == [
        "sample-app-development-backend",
        "sample-app-development-network",
    ]
    assert _total_vpc_count(assembly) == 1
    templates = {stack.id: Template.from_json(stack.template) for stack in assembly.stacks}
    _assert_shared_vpc_layout(templates["sample-app-development-network"])
    templates["sample-app-development-network"].resource_count_is("AWS::EC2::SecurityGroup", 1)
    backend_template = templates["sample-app-development-backend"]
    _assert_no_vpc_resources(backend_template)
    backend_template.resource_count_is("AWS::ECR::Repository", 1)
    backend_template.resource_count_is("AWS::ECS::Cluster", 1)
    backend_template.resource_count_is("AWS::ECS::Service", 1)
    _assert_alb_layout(backend_template, expected_security_groups=1)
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
            "sample-app-development-network",
            "sample-app-development-frontend",
            "sample-app-development-backend",
            "sample-app-development-database",
        ]
    )
    assert sorted(stack.id for stack in assembly.stacks) == expected_stacks
    assert _total_vpc_count(assembly) == 1

    for artifact in assembly.stacks:
        template = Template.from_json(artifact.template)
        template.resource_count_is("AWS::ECR::Repository", 0)
        if artifact.id == "sample-app-development-network":
            _assert_shared_vpc_layout(template)
            template.resource_count_is("AWS::EC2::SecurityGroup", 0)
        elif artifact.id == "sample-app-development-backend":
            _assert_no_vpc_resources(template)
            template.resource_count_is("AWS::ECS::Cluster", 1)
            _assert_alb_layout(template)
        elif artifact.id == "sample-app-development-database":
            _assert_no_vpc_resources(template)
            template.resource_count_is("AWS::RDS::DBInstance", 1)
            template.resource_count_is("AWS::EC2::SecurityGroup", 1)
            template.resource_count_is("AWS::EC2::SecurityGroupIngress", 0)
        else:
            template.resource_count_is("AWS::ECS::Cluster", 0)
            _assert_no_vpc_resources(template)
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
            "sample-app-development-network",
            "sample-app-development-frontend",
            "sample-app-development-backend",
            "sample-app-development-database",
        ]
    )
    assert sorted(stack.id for stack in assembly.stacks) == expected_stacks
    assert _total_vpc_count(assembly) == 1

    for artifact in assembly.stacks:
        template = Template.from_json(artifact.template)
        if artifact.id == "sample-app-development-network":
            _assert_shared_vpc_layout(template)
            template.resource_count_is("AWS::EC2::SecurityGroup", 1)
        elif artifact.id == "sample-app-development-backend":
            _assert_no_vpc_resources(template)
            template.resource_count_is("AWS::ECR::Repository", 1)
            template.resource_count_is("AWS::ECS::Cluster", 1)
            template.resource_count_is("AWS::ECS::Service", 1)
            _assert_no_alb_resources(template, expected_security_groups=0)
        elif artifact.id == "sample-app-development-database":
            _assert_no_vpc_resources(template)
            template.resource_count_is("AWS::RDS::DBInstance", 1)
            template.resource_count_is("AWS::EC2::SecurityGroup", 1)
            template.resource_count_is("AWS::EC2::SecurityGroupIngress", 1)
        else:
            _assert_no_vpc_resources(template)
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
            "sample-app-development-network",
            "sample-app-development-frontend",
            "sample-app-development-backend",
            "sample-app-development-database",
        ]
    )
    assert sorted(stack.id for stack in assembly.stacks) == expected_stacks
    assert _total_vpc_count(assembly) == 1

    for artifact in assembly.stacks:
        template = Template.from_json(artifact.template)
        template.resource_count_is("AWS::ECS::Cluster", 0)
        if artifact.id == "sample-app-development-network":
            _assert_no_alb_resources(template)
            _assert_shared_vpc_layout(template)
            template.resource_count_is("AWS::EC2::SecurityGroup", 0)
        elif artifact.id == "sample-app-development-backend":
            _assert_no_alb_resources(template)
            _assert_no_vpc_resources(template)
            template.resource_count_is("AWS::ECR::Repository", 1)
            assert len(artifact.template.get("Resources", {})) == 1
        elif artifact.id == "sample-app-development-database":
            _assert_no_alb_resources(template, expected_security_groups=1)
            _assert_no_vpc_resources(template)
            template.resource_count_is("AWS::RDS::DBInstance", 1)
            template.resource_count_is("AWS::EC2::SecurityGroup", 1)
            template.resource_count_is("AWS::EC2::SecurityGroupIngress", 0)
        else:
            _assert_no_alb_resources(template)
            _assert_no_vpc_resources(template)
            assert artifact.template.get("Resources", {}) == {}, (
                f"Stack {artifact.id} unexpectedly generated AWS resources: "
                f"{artifact.template.get('Resources')}"
            )


def test_full_app_synthesis_with_ec2_and_dockerhub_without_db_creates_no_aws_resources(
    tmp_path: Path,
) -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "deployment": {"provider": "ec2"},
                "registry": {"provider": "dockerhub"},
                "database": {"enabled": False},
            }
        )
    )
    app = build_app(config, outdir=str(tmp_path / "cdk-out-ec2-dockerhub"))
    assembly = app.synth()

    expected_stacks = sorted(
        [
            "sample-app-development-frontend",
            "sample-app-development-backend",
        ]
    )
    assert sorted(stack.id for stack in assembly.stacks) == expected_stacks
    assert _total_vpc_count(assembly) == 0

    for artifact in assembly.stacks:
        template = Template.from_json(artifact.template)
        _assert_no_vpc_resources(template)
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
