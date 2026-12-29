"""Isolated CDK construct synthesis tests verifying zero AWS resources."""

from __future__ import annotations

import json

import aws_cdk as cdk
import pytest
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_ecs as ecs
from aws_cdk import aws_secretsmanager as secretsmanager
from aws_cdk.assertions import Match, Template

from aws_infrastructure_template.config import (
    DatabaseConfig,
    EcrConfig,
    InfrastructureConfig,
    NetworkConfig,
)
from aws_infrastructure_template.providers.cdk.constructs import (
    AlbConstruct,
    BackendConstruct,
    DatabaseConstruct,
    EcrRepositoryConstruct,
    EcsClusterConstruct,
    EcsFargateServiceConstruct,
    EcsFargateTaskDefinitionConstruct,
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


def test_database_construct_creates_rds_postgres_in_isolated_subnets(
    prod_config: InfrastructureConfig,
) -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestDatabaseConstructStack")
    vpc_construct = VpcConstruct(stack, "Vpc")
    backend_sg = ec2.SecurityGroup(stack, "BackendSg", vpc=vpc_construct.vpc)
    construct = DatabaseConstruct(
        stack,
        "Database",
        config=prod_config.database,
        environment=prod_config.environment,
        vpc=vpc_construct.vpc,
        backend_security_group=backend_sg,
    )

    assert construct.component_name == "database"
    assert construct.secret is not None
    assert construct.instance is not None

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::RDS::DBInstance", 1)
    template.resource_count_is("AWS::RDS::DBSubnetGroup", 1)
    template.resource_count_is("AWS::SecretsManager::Secret", 1)
    template.resource_count_is("AWS::SecretsManager::SecretTargetAttachment", 1)
    template.resource_count_is("AWS::KMS::Key", 0)
    template.resource_count_is("AWS::EC2::SecurityGroup", 2)
    template.resource_count_is("AWS::EC2::SecurityGroupIngress", 1)

    isolated_subnet_ids = {
        stack.get_logical_id(subnet.node.default_child)
        for subnet in vpc_construct.vpc.isolated_subnets
    }
    resources = template.to_json().get("Resources", {})
    subnet_group_res = next(
        res for res in resources.values() if res["Type"] == "AWS::RDS::DBSubnetGroup"
    )
    assert {s["Ref"] for s in subnet_group_res["Properties"]["SubnetIds"]} == isolated_subnet_ids

    db_sg_id = stack.get_logical_id(construct.security_group.node.default_child)
    backend_sg_id = stack.get_logical_id(backend_sg.node.default_child)
    template.has_resource_properties(
        "AWS::EC2::SecurityGroupIngress",
        {
            "IpProtocol": "tcp",
            "FromPort": prod_config.database.port,
            "ToPort": prod_config.database.port,
            "GroupId": {"Fn::GetAtt": [db_sg_id, "GroupId"]},
            "SourceSecurityGroupId": {"Fn::GetAtt": [backend_sg_id, "GroupId"]},
            "CidrIp": Match.absent(),
        },
    )
    template.has_resource(
        "AWS::RDS::DBInstance",
        {
            "DeletionPolicy": "Retain",
            "UpdateReplacePolicy": "Retain",
            "Properties": Match.object_like(
                {
                    "Engine": "postgres",
                    "EngineVersion": "16",
                    "DBInstanceClass": "db.t4g.medium",
                    "DBName": "appdb",
                    "Port": "5432",
                    "AllocatedStorage": "50",
                    "MaxAllocatedStorage": 200,
                    "StorageType": "gp3",
                    "StorageEncrypted": True,
                    "KmsKeyId": Match.absent(),
                    "PubliclyAccessible": False,
                    "MultiAZ": True,
                    "DeletionProtection": True,
                    "BackupRetentionPeriod": 14,
                    "VPCSecurityGroups": [{"Fn::GetAtt": [db_sg_id, "GroupId"]}],
                }
            ),
        },
    )
    template.has_resource(
        "AWS::SecretsManager::Secret",
        {
            "DeletionPolicy": "Retain",
            "UpdateReplacePolicy": "Retain",
        },
    )
    template.has_resource(
        "AWS::SecretsManager::SecretTargetAttachment",
        {
            "DeletionPolicy": Match.absent(),
            "UpdateReplacePolicy": Match.absent(),
        },
    )
    assert resources[db_sg_id]["DeletionPolicy"] == "Retain"
    assert resources[db_sg_id]["UpdateReplacePolicy"] == "Retain"
    template.has_resource(
        "AWS::EC2::SecurityGroupIngress",
        {
            "DeletionPolicy": "Retain",
            "UpdateReplacePolicy": "Retain",
        },
    )


def test_database_construct_without_backend_security_group_creates_no_ingress(
    dev_config: InfrastructureConfig,
) -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestDatabaseNoBackendSgStack")
    vpc_construct = VpcConstruct(stack, "Vpc")
    DatabaseConstruct(
        stack,
        "Database",
        config=dev_config.database,
        environment=dev_config.environment,
        vpc=vpc_construct.vpc,
    )

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::RDS::DBInstance", 1)
    template.resource_count_is("AWS::EC2::SecurityGroup", 1)
    template.resource_count_is("AWS::EC2::SecurityGroupIngress", 0)
    template.has_resource_properties(
        "AWS::EC2::SecurityGroup",
        {
            "SecurityGroupIngress": Match.absent(),
        },
    )


def test_database_construct_supports_custom_port_gp2_and_disabled_autoscaling() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestDatabaseCustomOptionsStack")
    vpc_construct = VpcConstruct(stack, "Vpc")
    db_config = DatabaseConfig(
        engine="postgres",
        engine_version="15",
        instance_class="db.t4g.small",
        allocated_storage_gib=30,
        max_allocated_storage_gib=None,
        storage_type="gp2",
        database_name="custom_db",
        port=5433,
        backup_retention_days=3,
    )
    DatabaseConstruct(
        stack,
        "Database",
        config=db_config,
        environment="development",
        vpc=vpc_construct.vpc,
    )

    template = Template.from_stack(stack)
    template.has_resource(
        "AWS::RDS::DBInstance",
        {
            "DeletionPolicy": "Delete",
            "UpdateReplacePolicy": "Delete",
            "Properties": Match.object_like(
                {
                    "Engine": "postgres",
                    "EngineVersion": "15",
                    "DBInstanceClass": "db.t4g.small",
                    "DBName": "custom_db",
                    "Port": "5433",
                    "AllocatedStorage": "30",
                    "MaxAllocatedStorage": Match.absent(),
                    "StorageType": "gp2",
                    "StorageEncrypted": True,
                    "PubliclyAccessible": False,
                    "BackupRetentionPeriod": 3,
                    "MultiAZ": False,
                    "DeletionProtection": False,
                }
            ),
        },
    )


@pytest.mark.parametrize(
    ("overrides", "error_match"),
    [
        ({"engine": "mysql"}, "only 'postgres' is supported"),
        ({"storage_type": "io1", "allocated_storage_gib": 100}, "IOPS"),
        ({"storage_type": "io2", "allocated_storage_gib": 100}, "IOPS"),
        ({"publicly_accessible": True}, "publicly_accessible=True"),
        ({"encryption_at_rest": False}, "encryption_at_rest=False"),
        ({"engine_version": "16.4"}, "Unsupported PostgreSQL engine_version"),
        ({"engine_version": "99"}, "Unsupported PostgreSQL engine_version"),
    ],
)
def test_database_construct_rejects_unsupported_config(
    overrides: dict[str, object],
    error_match: str,
) -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestDatabaseInvalidConfigStack")
    vpc_construct = VpcConstruct(stack, "Vpc")
    db_config = DatabaseConfig.model_validate(overrides)
    with pytest.raises(ValueError, match=error_match):
        DatabaseConstruct(
            stack,
            "Database",
            config=db_config,
            environment="development",
            vpc=vpc_construct.vpc,
        )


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
    vpc_only_app = cdk.App()
    vpc_only_stack = cdk.Stack(vpc_only_app, "TestEcsClusterVpcOnlyStack")
    VpcConstruct(vpc_only_stack, "Vpc")
    vpc_only_resources = Template.from_stack(vpc_only_stack).to_json().get("Resources", {})

    app = cdk.App()
    stack = cdk.Stack(app, "TestEcsClusterConstructStack")
    vpc_construct = VpcConstruct(stack, "Vpc")
    construct = EcsClusterConstruct(stack, "Ecs", vpc=vpc_construct.vpc)

    assert isinstance(construct.cluster, ecs.Cluster)
    assert construct.cluster.vpc is vpc_construct.vpc

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECS::Cluster", 1)
    template.resource_count_is("AWS::EC2::VPC", 1)
    template.resource_count_is("AWS::AutoScaling::AutoScalingGroup", 0)
    template.resource_count_is("AWS::EC2::Instance", 0)
    template.resource_count_is("AWS::ECS::CapacityProvider", 0)
    template.resource_count_is("AWS::ECS::Service", 0)
    template.resource_count_is("AWS::EC2::SecurityGroup", 0)
    template.has_resource_properties(
        "AWS::ECS::Cluster",
        {
            "ClusterName": Match.absent(),
        },
    )
    resources = template.to_json().get("Resources", {})
    assert len(resources) == len(vpc_only_resources) + 1


def test_vpc_construct_creates_three_tier_vpc_with_defaults() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestVpcConstructStack")
    construct = VpcConstruct(stack, "Vpc")

    assert construct.vpc is not None
    assert len(construct.vpc.public_subnets) == 2
    assert len(construct.vpc.private_subnets) == 2
    assert len(construct.vpc.isolated_subnets) == 2

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::EC2::VPC", 1)
    template.resource_count_is("AWS::EC2::Subnet", 6)
    template.resource_count_is("AWS::EC2::InternetGateway", 1)
    template.resource_count_is("AWS::EC2::VPCGatewayAttachment", 1)
    template.resource_count_is("AWS::EC2::NatGateway", 1)
    template.resource_count_is("AWS::ECS::Service", 0)
    template.resource_count_is("AWS::ElasticLoadBalancingV2::LoadBalancer", 0)
    template.resource_count_is("AWS::EC2::SecurityGroup", 0)
    template.has_resource_properties("AWS::EC2::VPC", {"CidrBlock": "10.0.0.0/16"})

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
    non_public_subnets = {
        logical_id: res
        for logical_id, res in subnets.items()
        if res["Properties"].get("MapPublicIpOnLaunch") is False
    }
    private_subnets: dict[str, dict[str, object]] = {}
    isolated_subnets: dict[str, dict[str, object]] = {}
    for subnet_id, res in non_public_subnets.items():
        rt_id = subnet_to_route_table[subnet_id]
        default_routes = [
            route
            for route in routes_by_rt.get(rt_id, [])
            if route.get("DestinationCidrBlock") == "0.0.0.0/0"
        ]
        if default_routes:
            private_subnets[subnet_id] = res
            assert len(default_routes) == 1
            assert default_routes[0].get("NatGatewayId") == nat_ref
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


def test_vpc_construct_applies_custom_network_config() -> None:
    app = cdk.App()
    stack = cdk.Stack(
        app,
        "TestVpcConstructCustomStack",
        env=cdk.Environment(account="111111111111", region="us-east-1"),
    )
    network_config = NetworkConfig(
        cidr="10.42.0.0/20",
        availability_zones=["us-east-1a", "us-east-1b"],
        public_subnet_cidr_mask=26,
        private_subnet_cidr_mask=25,
        isolated_subnet_cidr_mask=25,
        nat_gateways=2,
    )
    construct = VpcConstruct(stack, "Vpc", config=network_config)

    assert len(construct.vpc.public_subnets) == 2
    assert len(construct.vpc.private_subnets) == 2
    assert len(construct.vpc.isolated_subnets) == 2

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::EC2::VPC", 1)
    template.resource_count_is("AWS::EC2::Subnet", 6)
    template.resource_count_is("AWS::EC2::NatGateway", 2)
    template.has_resource_properties("AWS::EC2::VPC", {"CidrBlock": "10.42.0.0/20"})
    assert {subnet.availability_zone for subnet in construct.vpc.public_subnets} == {
        "us-east-1a",
        "us-east-1b",
    }
    assert all(subnet.ipv4_cidr_block.endswith("/26") for subnet in construct.vpc.public_subnets)
    assert all(subnet.ipv4_cidr_block.endswith("/25") for subnet in construct.vpc.private_subnets)
    assert all(subnet.ipv4_cidr_block.endswith("/25") for subnet in construct.vpc.isolated_subnets)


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

    alb_subnets = resources[alb_ids[0]]["Properties"]["Subnets"]
    assert len(alb_subnets) == len(public_subnet_ids)
    assert {subnet["Ref"] for subnet in alb_subnets} == public_subnet_ids

    template.has_resource_properties(
        "AWS::ElasticLoadBalancingV2::LoadBalancer",
        {
            "Scheme": "internet-facing",
            "Type": "application",
            "SecurityGroups": [{"Fn::GetAtt": [sg_ids[0], "GroupId"]}],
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


def _statement_actions(statement: dict[str, object]) -> set[str]:
    action = statement.get("Action")
    if isinstance(action, str):
        return {action}
    if isinstance(action, list):
        return {item for item in action if isinstance(item, str)}
    return set()


def test_ecs_fargate_task_definition_construct_defaults() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestEcsFargateTaskDefDefaultsStack")
    ecr_construct = EcrRepositoryConstruct(stack, "Ecr", config=EcrConfig())
    task_def_construct = EcsFargateTaskDefinitionConstruct(
        stack,
        "TaskDef",
        ecr_repository=ecr_construct.repository,
        image_tag="v1.0.0",
        container_port=8000,
    )

    assert task_def_construct.execution_role is not None
    assert task_def_construct.log_group is not None
    assert task_def_construct.task_definition is not None
    assert task_def_construct.container is not None

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECS::TaskDefinition", 1)
    template.resource_count_is("AWS::ECS::Service", 0)
    template.resource_count_is("AWS::ECS::Cluster", 0)
    # CDK's FargateTaskDefinition also creates an empty default TaskRole when none is passed.
    template.resource_count_is("AWS::IAM::Role", 2)
    template.resource_count_is("AWS::IAM::Policy", 1)
    template.resource_count_is("AWS::Logs::LogGroup", 1)
    template.resource_count_is("AWS::ECR::Repository", 1)

    resources = template.to_json().get("Resources", {})
    repo_ids = [
        logical_id for logical_id, res in resources.items() if res["Type"] == "AWS::ECR::Repository"
    ]
    log_group_ids = [
        logical_id for logical_id, res in resources.items() if res["Type"] == "AWS::Logs::LogGroup"
    ]
    policy_ids = [
        logical_id for logical_id, res in resources.items() if res["Type"] == "AWS::IAM::Policy"
    ]
    task_def_res = next(
        res for res in resources.values() if res["Type"] == "AWS::ECS::TaskDefinition"
    )
    assert len(repo_ids) == 1
    assert len(log_group_ids) == 1
    assert len(policy_ids) == 1

    repo_id = repo_ids[0]
    execution_role_id = task_def_res["Properties"]["ExecutionRoleArn"]["Fn::GetAtt"][0]
    log_group_id = log_group_ids[0]
    policy_id = policy_ids[0]

    assert resources[execution_role_id]["Type"] == "AWS::IAM::Role"
    assert resources[execution_role_id]["Properties"]["AssumeRolePolicyDocument"] == {
        "Statement": [
            {
                "Action": "sts:AssumeRole",
                "Effect": "Allow",
                "Principal": {"Service": "ecs-tasks.amazonaws.com"},
            }
        ],
        "Version": "2012-10-17",
    }
    assert "ManagedPolicyArns" not in resources[execution_role_id]["Properties"]

    template.has_resource(
        "AWS::Logs::LogGroup",
        {
            "DeletionPolicy": "Retain",
            "UpdateReplacePolicy": "Retain",
            "Properties": {
                "RetentionInDays": 30,
            },
        },
    )

    policy_props = resources[policy_id]["Properties"]
    assert policy_props["Roles"] == [{"Ref": execution_role_id}]
    statements: list[dict[str, object]] = policy_props["PolicyDocument"]["Statement"]

    ecr_repo_arn = {"Fn::GetAtt": [repo_id, "Arn"]}
    log_group_arn = {"Fn::GetAtt": [log_group_id, "Arn"]}

    ecr_pull_stmt = next(stmt for stmt in statements if stmt.get("Resource") == ecr_repo_arn)
    assert ecr_pull_stmt.get("Effect") == "Allow"
    assert {
        "ecr:BatchCheckLayerAvailability",
        "ecr:GetDownloadUrlForLayer",
        "ecr:BatchGetImage",
    }.issubset(_statement_actions(ecr_pull_stmt))

    ecr_auth_stmt = next(
        stmt for stmt in statements if "ecr:GetAuthorizationToken" in _statement_actions(stmt)
    )
    assert ecr_auth_stmt.get("Effect") == "Allow"
    assert ecr_auth_stmt.get("Resource") == "*"

    logs_write_stmt = next(stmt for stmt in statements if stmt.get("Resource") == log_group_arn)
    assert logs_write_stmt.get("Effect") == "Allow"
    assert {"logs:CreateLogStream", "logs:PutLogEvents"}.issubset(
        _statement_actions(logs_write_stmt)
    )

    template.has_resource_properties(
        "AWS::ECS::TaskDefinition",
        {
            "Cpu": "256",
            "Memory": "512",
            "NetworkMode": "awsvpc",
            "RequiresCompatibilities": ["FARGATE"],
            "ExecutionRoleArn": {"Fn::GetAtt": [execution_role_id, "Arn"]},
            "ContainerDefinitions": [
                Match.object_like(
                    {
                        "Name": "backend",
                        "Essential": True,
                        "PortMappings": [
                            {
                                "ContainerPort": 8000,
                                "Protocol": "tcp",
                            }
                        ],
                        "LogConfiguration": {
                            "LogDriver": "awslogs",
                            "Options": {
                                "awslogs-group": {"Ref": log_group_id},
                                "awslogs-region": {"Ref": "AWS::Region"},
                                "awslogs-stream-prefix": "backend",
                            },
                        },
                        "HealthCheck": {
                            "Command": [
                                "CMD-SHELL",
                                (
                                    'python -c "import urllib.request; '
                                    "urllib.request.urlopen('http://127.0.0.1:8000/health', "
                                    'timeout=3)" || exit 1'
                                ),
                            ],
                            "Interval": 30,
                            "Timeout": 5,
                            "Retries": 3,
                            "StartPeriod": 30,
                        },
                    }
                )
            ],
        },
    )

    container_defs = task_def_res["Properties"]["ContainerDefinitions"]
    assert len(container_defs) == 1
    image_join = container_defs[0]["Image"]
    assert "Fn::Join" in image_join
    image_parts = json.dumps(image_join["Fn::Join"][1])
    assert repo_id in image_parts
    assert ":v1.0.0" in image_parts


def test_ecs_fargate_task_definition_construct_custom_port_and_sizing() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestEcsFargateTaskDefCustomStack")
    ecr_construct = EcrRepositoryConstruct(stack, "Ecr", config=EcrConfig())
    EcsFargateTaskDefinitionConstruct(
        stack,
        "TaskDef",
        ecr_repository=ecr_construct.repository,
        image_tag="sha-abc123",
        container_port=8080,
        cpu=512,
        memory_limit_mib=1024,
    )

    template = Template.from_stack(stack)
    resources = template.to_json().get("Resources", {})
    repo_ids = [
        logical_id for logical_id, res in resources.items() if res["Type"] == "AWS::ECR::Repository"
    ]
    assert len(repo_ids) == 1
    repo_id = repo_ids[0]

    template.resource_count_is("AWS::ECS::TaskDefinition", 1)
    template.has_resource_properties(
        "AWS::ECS::TaskDefinition",
        {
            "Cpu": "512",
            "Memory": "1024",
            "NetworkMode": "awsvpc",
            "RequiresCompatibilities": ["FARGATE"],
            "ContainerDefinitions": [
                Match.object_like(
                    {
                        "Name": "backend",
                        "Essential": True,
                        "PortMappings": [
                            {
                                "ContainerPort": 8080,
                                "Protocol": "tcp",
                            }
                        ],
                    }
                )
            ],
        },
    )

    task_def_res = next(
        res for res in resources.values() if res["Type"] == "AWS::ECS::TaskDefinition"
    )
    image_parts = json.dumps(task_def_res["Properties"]["ContainerDefinitions"][0]["Image"])
    assert repo_id in image_parts
    assert ":sha-abc123" in image_parts


def test_ecs_fargate_task_definition_construct_custom_health_check_path() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestEcsFargateTaskDefHealthPathStack")
    ecr_construct = EcrRepositoryConstruct(stack, "Ecr", config=EcrConfig())
    EcsFargateTaskDefinitionConstruct(
        stack,
        "TaskDef",
        ecr_repository=ecr_construct.repository,
        image_tag="v1.2.3",
        container_port=8080,
        health_check_path="/readyz",
    )

    template = Template.from_stack(stack)
    template.has_resource_properties(
        "AWS::ECS::TaskDefinition",
        {
            "ContainerDefinitions": [
                Match.object_like(
                    {
                        "Name": "backend",
                        "HealthCheck": {
                            "Command": [
                                "CMD-SHELL",
                                (
                                    'python -c "import urllib.request; '
                                    "urllib.request.urlopen('http://127.0.0.1:8080/readyz', "
                                    'timeout=3)" || exit 1'
                                ),
                            ],
                            "Interval": 30,
                            "Timeout": 5,
                            "Retries": 3,
                            "StartPeriod": 30,
                        },
                    }
                )
            ],
        },
    )


def test_ecs_fargate_task_definition_construct_custom_health_check_command() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestEcsFargateTaskDefHealthCmdStack")
    ecr_construct = EcrRepositoryConstruct(stack, "Ecr", config=EcrConfig())
    custom_command = ["CMD-SHELL", "curl -f http://127.0.0.1:8000/livez || exit 1"]
    EcsFargateTaskDefinitionConstruct(
        stack,
        "TaskDef",
        ecr_repository=ecr_construct.repository,
        image_tag="v1.2.3",
        container_port=8000,
        health_check_path="/ignored",
        health_check_command=custom_command,
        health_check_interval=60,
        health_check_timeout=10,
        health_check_retries=5,
        health_check_start_period=45,
    )

    template = Template.from_stack(stack)
    template.has_resource_properties(
        "AWS::ECS::TaskDefinition",
        {
            "ContainerDefinitions": [
                Match.object_like(
                    {
                        "Name": "backend",
                        "HealthCheck": {
                            "Command": custom_command,
                            "Interval": 60,
                            "Timeout": 10,
                            "Retries": 5,
                            "StartPeriod": 45,
                        },
                    }
                )
            ],
        },
    )


def test_ecs_fargate_service_construct_with_alb_defaults() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestEcsFargateServiceWithAlbStack")
    vpc_construct = VpcConstruct(stack, "Vpc")
    cluster_construct = EcsClusterConstruct(stack, "Cluster", vpc=vpc_construct.vpc)
    alb_construct = AlbConstruct(stack, "Alb", vpc=vpc_construct.vpc, target_port=8000)
    ecr_construct = EcrRepositoryConstruct(stack, "Ecr", config=EcrConfig())
    task_def_construct = EcsFargateTaskDefinitionConstruct(
        stack,
        "TaskDef",
        ecr_repository=ecr_construct.repository,
        image_tag="v1.0.0",
        container_port=8000,
    )
    service_construct = EcsFargateServiceConstruct(
        stack,
        "Service",
        cluster=cluster_construct.cluster,
        task_definition=task_def_construct.task_definition,
        vpc=vpc_construct.vpc,
        container_port=8000,
        alb_security_group=alb_construct.security_group,
        target_group=alb_construct.target_group,
    )

    assert service_construct.security_group is not None
    assert service_construct.service is not None

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECS::Service", 1)
    template.resource_count_is("AWS::EC2::SecurityGroup", 2)
    template.resource_count_is("AWS::EC2::SecurityGroupIngress", 1)

    resources = template.to_json().get("Resources", {})
    vpc_id = next(
        logical_id for logical_id, res in resources.items() if res["Type"] == "AWS::EC2::VPC"
    )
    cluster_id = next(
        logical_id for logical_id, res in resources.items() if res["Type"] == "AWS::ECS::Cluster"
    )
    task_def_id = next(
        logical_id
        for logical_id, res in resources.items()
        if res["Type"] == "AWS::ECS::TaskDefinition"
    )
    target_group_id = next(
        logical_id
        for logical_id, res in resources.items()
        if res["Type"] == "AWS::ElasticLoadBalancingV2::TargetGroup"
    )
    private_subnet_ids = {
        stack.get_logical_id(subnet.node.default_child)
        for subnet in vpc_construct.vpc.private_subnets
    }
    isolated_subnet_ids = {
        stack.get_logical_id(subnet.node.default_child)
        for subnet in vpc_construct.vpc.isolated_subnets
    }
    assert len(private_subnet_ids) == 2
    assert len(isolated_subnet_ids) == 2
    assert private_subnet_ids.isdisjoint(isolated_subnet_ids)

    service_sg_id = stack.get_logical_id(service_construct.security_group.node.default_child)
    alb_sg_id = stack.get_logical_id(alb_construct.security_group.node.default_child)

    service_sg_props = resources[service_sg_id]["Properties"]
    assert service_sg_props["VpcId"] == {"Ref": vpc_id}
    assert "SecurityGroupIngress" not in service_sg_props
    assert service_sg_props["SecurityGroupEgress"] == [
        {
            "CidrIp": "0.0.0.0/0",
            "Description": "Allow all outbound traffic by default",
            "IpProtocol": "-1",
        }
    ]

    template.has_resource_properties(
        "AWS::EC2::SecurityGroupIngress",
        {
            "FromPort": 8000,
            "ToPort": 8000,
            "IpProtocol": "tcp",
            "GroupId": {"Fn::GetAtt": [service_sg_id, "GroupId"]},
            "SourceSecurityGroupId": {"Fn::GetAtt": [alb_sg_id, "GroupId"]},
            "CidrIp": Match.absent(),
        },
    )

    service_res = next(res for res in resources.values() if res["Type"] == "AWS::ECS::Service")
    service_subnets = service_res["Properties"]["NetworkConfiguration"]["AwsvpcConfiguration"][
        "Subnets"
    ]
    assert len(service_subnets) == 2
    assert {subnet["Ref"] for subnet in service_subnets} == private_subnet_ids

    template.has_resource_properties(
        "AWS::ECS::Service",
        {
            "Cluster": {"Ref": cluster_id},
            "TaskDefinition": {"Ref": task_def_id},
            "LaunchType": "FARGATE",
            "DesiredCount": 1,
            "NetworkConfiguration": {
                "AwsvpcConfiguration": {
                    "AssignPublicIp": "DISABLED",
                    "SecurityGroups": [{"Fn::GetAtt": [service_sg_id, "GroupId"]}],
                }
            },
            "LoadBalancers": [
                {
                    "ContainerName": "backend",
                    "ContainerPort": 8000,
                    "TargetGroupArn": {"Ref": target_group_id},
                }
            ],
            "DeploymentConfiguration": Match.object_like(
                {
                    "DeploymentCircuitBreaker": {
                        "Enable": True,
                        "Rollback": True,
                    }
                }
            ),
        },
    )


def test_ecs_fargate_service_construct_with_alb_security_group_only() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestEcsFargateServiceAlbSgOnlyStack")
    vpc_construct = VpcConstruct(stack, "Vpc")
    cluster_construct = EcsClusterConstruct(stack, "Cluster", vpc=vpc_construct.vpc)
    alb_construct = AlbConstruct(stack, "Alb", vpc=vpc_construct.vpc, target_port=8080)
    ecr_construct = EcrRepositoryConstruct(stack, "Ecr", config=EcrConfig())
    task_def_construct = EcsFargateTaskDefinitionConstruct(
        stack,
        "TaskDef",
        ecr_repository=ecr_construct.repository,
        image_tag="v1.0.0",
        container_port=8080,
    )
    service_construct = EcsFargateServiceConstruct(
        stack,
        "Service",
        cluster=cluster_construct.cluster,
        task_definition=task_def_construct.task_definition,
        vpc=vpc_construct.vpc,
        container_port=8080,
        alb_security_group=alb_construct.security_group,
    )

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECS::Service", 1)
    template.resource_count_is("AWS::EC2::SecurityGroupIngress", 1)

    service_sg_id = stack.get_logical_id(service_construct.security_group.node.default_child)
    alb_sg_id = stack.get_logical_id(alb_construct.security_group.node.default_child)

    template.has_resource_properties(
        "AWS::EC2::SecurityGroupIngress",
        {
            "FromPort": 8080,
            "ToPort": 8080,
            "IpProtocol": "tcp",
            "GroupId": {"Fn::GetAtt": [service_sg_id, "GroupId"]},
            "SourceSecurityGroupId": {"Fn::GetAtt": [alb_sg_id, "GroupId"]},
            "CidrIp": Match.absent(),
        },
    )
    template.has_resource_properties(
        "AWS::ECS::Service",
        {
            "LaunchType": "FARGATE",
            "DesiredCount": 1,
            "LoadBalancers": Match.absent(),
        },
    )


def test_ecs_fargate_service_construct_without_alb_and_custom_desired_count() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestEcsFargateServiceNoAlbStack")
    vpc_construct = VpcConstruct(stack, "Vpc")
    cluster_construct = EcsClusterConstruct(stack, "Cluster", vpc=vpc_construct.vpc)
    ecr_construct = EcrRepositoryConstruct(stack, "Ecr", config=EcrConfig())
    task_def_construct = EcsFargateTaskDefinitionConstruct(
        stack,
        "TaskDef",
        ecr_repository=ecr_construct.repository,
        image_tag="v1.0.0",
        container_port=8080,
    )
    service_construct = EcsFargateServiceConstruct(
        stack,
        "Service",
        cluster=cluster_construct.cluster,
        task_definition=task_def_construct.task_definition,
        vpc=vpc_construct.vpc,
        container_port=8080,
        desired_count=3,
    )

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECS::Service", 1)
    template.resource_count_is("AWS::EC2::SecurityGroup", 1)
    template.resource_count_is("AWS::EC2::SecurityGroupIngress", 0)
    template.resource_count_is("AWS::ElasticLoadBalancingV2::TargetGroup", 0)

    resources = template.to_json().get("Resources", {})
    vpc_id = next(
        logical_id for logical_id, res in resources.items() if res["Type"] == "AWS::EC2::VPC"
    )
    private_subnet_ids = {
        stack.get_logical_id(subnet.node.default_child)
        for subnet in vpc_construct.vpc.private_subnets
    }
    assert len(private_subnet_ids) == 2

    service_sg_id = stack.get_logical_id(service_construct.security_group.node.default_child)
    service_sg_props = resources[service_sg_id]["Properties"]
    assert service_sg_props["VpcId"] == {"Ref": vpc_id}
    assert "SecurityGroupIngress" not in service_sg_props

    service_res = next(res for res in resources.values() if res["Type"] == "AWS::ECS::Service")
    service_subnets = service_res["Properties"]["NetworkConfiguration"]["AwsvpcConfiguration"][
        "Subnets"
    ]
    assert len(service_subnets) == 2
    assert {subnet["Ref"] for subnet in service_subnets} == private_subnet_ids

    template.has_resource_properties(
        "AWS::ECS::Service",
        {
            "LaunchType": "FARGATE",
            "DesiredCount": 3,
            "NetworkConfiguration": {
                "AwsvpcConfiguration": {
                    "AssignPublicIp": "DISABLED",
                    "SecurityGroups": [{"Fn::GetAtt": [service_sg_id, "GroupId"]}],
                }
            },
            "LoadBalancers": Match.absent(),
        },
    )


@pytest.mark.parametrize(
    ("enabled", "rollback"),
    [
        (True, False),
        (False, False),
    ],
)
def test_ecs_fargate_service_construct_custom_deployment_circuit_breaker(
    enabled: bool,
    rollback: bool,
) -> None:
    app = cdk.App()
    stack = cdk.Stack(app, f"TestEcsFargateServiceCircuitBreaker{enabled}{rollback}Stack")
    vpc_construct = VpcConstruct(stack, "Vpc")
    cluster_construct = EcsClusterConstruct(stack, "Cluster", vpc=vpc_construct.vpc)
    ecr_construct = EcrRepositoryConstruct(stack, "Ecr", config=EcrConfig())
    task_def_construct = EcsFargateTaskDefinitionConstruct(
        stack,
        "TaskDef",
        ecr_repository=ecr_construct.repository,
        image_tag="v1.0.0",
        container_port=8000,
    )
    service_construct = EcsFargateServiceConstruct(
        stack,
        "Service",
        cluster=cluster_construct.cluster,
        task_definition=task_def_construct.task_definition,
        vpc=vpc_construct.vpc,
        container_port=8000,
        deployment_circuit_breaker_enabled=enabled,
        deployment_circuit_breaker_rollback=rollback,
    )

    service_sg_id = stack.get_logical_id(service_construct.security_group.node.default_child)
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECS::Service", 1)
    template.has_resource_properties(
        "AWS::ECS::Service",
        {
            "LaunchType": "FARGATE",
            "DesiredCount": 1,
            "NetworkConfiguration": {
                "AwsvpcConfiguration": {
                    "AssignPublicIp": "DISABLED",
                    "SecurityGroups": [{"Fn::GetAtt": [service_sg_id, "GroupId"]}],
                }
            },
            "DeploymentConfiguration": Match.object_like(
                {
                    "DeploymentCircuitBreaker": {
                        "Enable": enabled,
                        "Rollback": rollback,
                    }
                }
            ),
            "LoadBalancers": Match.absent(),
        },
    )


def test_ecs_fargate_service_construct_reuses_external_same_stack_security_group() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestEcsFargateServiceExternalSgStack")
    vpc_construct = VpcConstruct(stack, "Vpc")
    cluster_construct = EcsClusterConstruct(stack, "Cluster", vpc=vpc_construct.vpc)
    alb_construct = AlbConstruct(stack, "Alb", vpc=vpc_construct.vpc, target_port=8000)
    ecr_construct = EcrRepositoryConstruct(stack, "Ecr", config=EcrConfig())
    task_def_construct = EcsFargateTaskDefinitionConstruct(
        stack,
        "TaskDef",
        ecr_repository=ecr_construct.repository,
        image_tag="v1.0.0",
        container_port=8000,
    )
    external_sg = ec2.SecurityGroup(
        stack,
        "ExternalBackendSg",
        vpc=vpc_construct.vpc,
        allow_all_outbound=True,
    )
    service_construct = EcsFargateServiceConstruct(
        stack,
        "Service",
        cluster=cluster_construct.cluster,
        task_definition=task_def_construct.task_definition,
        vpc=vpc_construct.vpc,
        container_port=8000,
        security_group=external_sg,
        alb_security_group=alb_construct.security_group,
        target_group=alb_construct.target_group,
    )

    assert service_construct.security_group is external_sg

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::EC2::SecurityGroup", 2)
    template.resource_count_is("AWS::EC2::SecurityGroupIngress", 1)

    external_sg_id = stack.get_logical_id(external_sg.node.default_child)
    alb_sg_id = stack.get_logical_id(alb_construct.security_group.node.default_child)
    template.has_resource_properties(
        "AWS::EC2::SecurityGroupIngress",
        {
            "FromPort": 8000,
            "ToPort": 8000,
            "IpProtocol": "tcp",
            "GroupId": {"Fn::GetAtt": [external_sg_id, "GroupId"]},
            "SourceSecurityGroupId": {"Fn::GetAtt": [alb_sg_id, "GroupId"]},
            "CidrIp": Match.absent(),
        },
    )
    template.has_resource_properties(
        "AWS::ECS::Service",
        {
            "NetworkConfiguration": {
                "AwsvpcConfiguration": {
                    "SecurityGroups": [{"Fn::GetAtt": [external_sg_id, "GroupId"]}],
                }
            }
        },
    )


def test_ecs_fargate_service_construct_reuses_external_cross_stack_security_group() -> None:
    app = cdk.App()
    env = cdk.Environment(account="111111111111", region="us-east-1")
    network_stack = cdk.Stack(app, "TestExternalSgNetworkStack", env=env)
    vpc_construct = VpcConstruct(network_stack, "Vpc")
    external_sg = ec2.SecurityGroup(
        network_stack,
        "BackendSg",
        vpc=vpc_construct.vpc,
        allow_all_outbound=True,
    )

    service_stack = cdk.Stack(app, "TestExternalSgServiceStack", env=env)
    cluster_construct = EcsClusterConstruct(service_stack, "Cluster", vpc=vpc_construct.vpc)
    alb_construct = AlbConstruct(service_stack, "Alb", vpc=vpc_construct.vpc, target_port=8000)
    ecr_construct = EcrRepositoryConstruct(service_stack, "Ecr", config=EcrConfig())
    task_def_construct = EcsFargateTaskDefinitionConstruct(
        service_stack,
        "TaskDef",
        ecr_repository=ecr_construct.repository,
        image_tag="v1.0.0",
        container_port=8000,
    )
    service_construct = EcsFargateServiceConstruct(
        service_stack,
        "Service",
        cluster=cluster_construct.cluster,
        task_definition=task_def_construct.task_definition,
        vpc=vpc_construct.vpc,
        container_port=8000,
        security_group=external_sg,
        alb_security_group=alb_construct.security_group,
        target_group=alb_construct.target_group,
    )

    assert service_construct.security_group is external_sg

    network_template = Template.from_stack(network_stack)
    network_template.resource_count_is("AWS::EC2::SecurityGroup", 1)
    network_template.resource_count_is("AWS::EC2::SecurityGroupIngress", 0)

    service_template = Template.from_stack(service_stack)
    service_template.resource_count_is("AWS::EC2::SecurityGroup", 1)
    service_template.resource_count_is("AWS::EC2::SecurityGroupIngress", 1)
    alb_sg_id = service_stack.get_logical_id(alb_construct.security_group.node.default_child)
    service_template.has_resource_properties(
        "AWS::EC2::SecurityGroupIngress",
        {
            "FromPort": 8000,
            "ToPort": 8000,
            "IpProtocol": "tcp",
            "GroupId": {"Fn::ImportValue": Match.string_like_regexp("BackendSg")},
            "SourceSecurityGroupId": {"Fn::GetAtt": [alb_sg_id, "GroupId"]},
            "CidrIp": Match.absent(),
        },
    )
    assert network_stack in service_stack.dependencies
    assert service_stack not in network_stack.dependencies

def test_ecs_fargate_task_definition_construct_environment_and_secrets() -> None:
    app = cdk.App()
    stack = cdk.Stack(app, "TestEcsFargateTaskDefConfigStack")

    ecr_construct = EcrRepositoryConstruct(stack, "Ecr", config=EcrConfig())
    app_secret = secretsmanager.Secret(stack, "AppSecret")

    EcsFargateTaskDefinitionConstruct(
        stack,
        "TaskDef",
        ecr_repository=ecr_construct.repository,
        image_tag="v1.0.0",
        container_port=8000,
        environment={
            "ENVIRONMENT": "production",
            "DB_PORT": "5432",
        },
        secrets={
            "DB_PASSWORD": ecs.Secret.from_secrets_manager(app_secret),
        },
    )

    template = Template.from_stack(stack)
    resources = template.to_json().get("Resources", {})

    task_def = next(
        resource
        for resource in resources.values()
        if resource["Type"] == "AWS::ECS::TaskDefinition"
    )
    container = task_def["Properties"]["ContainerDefinitions"][0]

    assert container["Environment"] == [
        {"Name": "ENVIRONMENT", "Value": "production"},
        {"Name": "DB_PORT", "Value": "5432"},
    ]

    assert container["Secrets"] == [
        {
            "Name": "DB_PASSWORD",
            "ValueFrom": {
                "Ref": stack.get_logical_id(app_secret.node.default_child),
            },
        }
    ]

    assert "DB_PASSWORD" not in json.dumps(container.get("Environment", []))

    policies = [
        resource["Properties"]
        for resource in resources.values()
        if resource["Type"] == "AWS::IAM::Policy"
    ]

    secret_permission_found = any(
        statement.get("Effect") == "Allow"
        and "secretsmanager:GetSecretValue"
        in (
            statement.get("Action", [])
            if isinstance(statement.get("Action"), list)
            else [statement.get("Action")]
        )
        and statement.get("Resource")
        == {"Ref": stack.get_logical_id(app_secret.node.default_child)}
        for policy in policies
        for statement in policy["PolicyDocument"]["Statement"]
    )

    assert secret_permission_found
