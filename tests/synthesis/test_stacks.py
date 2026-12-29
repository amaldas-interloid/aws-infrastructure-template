"""Independent CDK stack synthesis tests verifying metadata, tags, and zero AWS resources."""

from __future__ import annotations

import json

import aws_cdk as cdk
import pytest
from aws_cdk import aws_ec2 as ec2
from aws_cdk.assertions import Match, Template

from aws_infrastructure_template.config import (
    CDK_DEFAULT_ACCOUNT_ENV,
    CDK_DEFAULT_REGION_ENV,
    ConfigValidationError,
    InfrastructureConfig,
)
from aws_infrastructure_template.contracts import CONTRACT_VERSION
from aws_infrastructure_template.providers.cdk.stacks import (
    BackendStack,
    BaseInfraStack,
    DatabaseStack,
    FrontendStack,
    NetworkStack,
)
from tests.conftest import make_config_dict

pytestmark = pytest.mark.synthesis


def _assert_shared_vpc_layout(template: Template, *, expected_nat_gateways: int = 1) -> None:
    template.resource_count_is("AWS::EC2::VPC", 1)
    template.resource_count_is("AWS::EC2::Subnet", 6)
    template.resource_count_is("AWS::EC2::InternetGateway", 1)
    template.resource_count_is("AWS::EC2::VPCGatewayAttachment", 1)
    template.resource_count_is("AWS::EC2::NatGateway", expected_nat_gateways)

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


def _assert_alb_layout(
    template: Template,
    *,
    target_port: int = 8000,
    expected_security_groups: int = 1,
) -> None:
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
            "Port": target_port,
            "Protocol": "HTTP",
            "TargetType": "ip",
        },
    )


def _assert_no_alb_resources(
    template: Template,
    *,
    expected_security_groups: int = 0,
) -> None:
    template.resource_count_is("AWS::ElasticLoadBalancingV2::LoadBalancer", 0)
    template.resource_count_is("AWS::ElasticLoadBalancingV2::Listener", 0)
    template.resource_count_is("AWS::ElasticLoadBalancingV2::TargetGroup", 0)
    template.resource_count_is("AWS::EC2::SecurityGroup", expected_security_groups)


def _assert_fargate_task_definition(
    template: Template,
    *,
    container_port: int = 8000,
    health_check_path: str = "/health",
    health_check_command: list[str] | None = None,
    health_check_interval: int = 30,
    health_check_timeout: int = 5,
    health_check_retries: int = 3,
    health_check_start_period: int = 30,
) -> None:
    template_json = template.to_json()
    parameters = template_json.get("Parameters", {})
    assert "BackendImageTag" in parameters
    image_tag_param = parameters["BackendImageTag"]
    assert image_tag_param["Type"] == "String"
    assert (
        image_tag_param["Description"]
        == "Immutable ECR image tag to deploy, such as a Git commit SHA."
    )
    assert "Default" not in image_tag_param

    template.resource_count_is("AWS::ECS::TaskDefinition", 1)
    template.resource_count_is("AWS::Logs::LogGroup", 1)
    template.resource_count_is("AWS::IAM::Role", 2)
    template.resource_count_is("AWS::IAM::Policy", 1)

    resources = template_json.get("Resources", {})
    repo_ids = [
        logical_id for logical_id, res in resources.items() if res["Type"] == "AWS::ECR::Repository"
    ]
    assert len(repo_ids) == 1
    repo_id = repo_ids[0]

    task_def_res = next(
        res for res in resources.values() if res["Type"] == "AWS::ECS::TaskDefinition"
    )
    props = task_def_res["Properties"]
    assert props["RequiresCompatibilities"] == ["FARGATE"]
    assert props["NetworkMode"] == "awsvpc"
    assert props["Cpu"] == "256"
    assert props["Memory"] == "512"

    container_defs = props["ContainerDefinitions"]
    assert len(container_defs) == 1
    container = container_defs[0]
    assert container["Name"] == "backend"
    assert container["Essential"] is True
    assert container["PortMappings"] == [
        {
            "ContainerPort": container_port,
            "Protocol": "tcp",
        }
    ]
    expected_command = (
        health_check_command
        if health_check_command is not None
        else [
            "CMD-SHELL",
            (
                'python -c "import urllib.request; '
                f"urllib.request.urlopen('http://127.0.0.1:{container_port}"
                f"{health_check_path}', timeout=3)\" || exit 1"
            ),
        ]
    )
    assert container["HealthCheck"] == {
        "Command": expected_command,
        "Interval": health_check_interval,
        "Timeout": health_check_timeout,
        "Retries": health_check_retries,
        "StartPeriod": health_check_start_period,
    }

    image_join = container["Image"]["Fn::Join"]
    assert image_join[0] == ""
    parts = image_join[1]
    assert {"Ref": repo_id} in parts
    assert {"Ref": "BackendImageTag"} in parts
    tag_index = parts.index({"Ref": "BackendImageTag"})
    assert tag_index > 0
    assert parts[tag_index - 1] == ":"


def _assert_no_fargate_task_definition(template: Template) -> None:
    template.resource_count_is("AWS::ECS::TaskDefinition", 0)
    template.resource_count_is("AWS::Logs::LogGroup", 0)
    template.resource_count_is("AWS::IAM::Role", 0)
    template.resource_count_is("AWS::IAM::Policy", 0)
    assert "BackendImageTag" not in template.to_json().get("Parameters", {})


def _assert_fargate_service(
    template: Template,
    *,
    stack: BackendStack,
    container_port: int = 8000,
    with_alb: bool = True,
    external_security_group: bool = False,
    deployment_circuit_breaker_enabled: bool = True,
    deployment_circuit_breaker_rollback: bool = True,
) -> None:
    assert stack.vpc is not None
    assert stack.ecs is not None
    assert stack.task_definition is not None
    assert stack.service is not None

    template.resource_count_is("AWS::ECS::Service", 1)
    resources = template.to_json().get("Resources", {})

    cluster_id = next(
        logical_id for logical_id, res in resources.items() if res["Type"] == "AWS::ECS::Cluster"
    )
    task_def_id = next(
        logical_id
        for logical_id, res in resources.items()
        if res["Type"] == "AWS::ECS::TaskDefinition"
    )

    if external_security_group:
        expected_group_id: object = {
            "Fn::ImportValue": Match.string_like_regexp("BackendSecurityGroup")
        }
        service_sg_id: str | None = None
    else:
        service_sg_id = stack.get_logical_id(
            service_construct_or_none := stack.service.security_group.node.default_child
        )
        assert service_construct_or_none is not None
        service_sg_props = resources[service_sg_id]["Properties"]
        assert "Fn::ImportValue" in service_sg_props["VpcId"]
        assert "SecurityGroupIngress" not in service_sg_props
        expected_group_id = {"Fn::GetAtt": [service_sg_id, "GroupId"]}

    service_res = next(res for res in resources.values() if res["Type"] == "AWS::ECS::Service")
    awsvpc_config = service_res["Properties"]["NetworkConfiguration"]["AwsvpcConfiguration"]
    assert len(awsvpc_config["Subnets"]) == len(stack.vpc.private_subnets)
    for subnet_ref in awsvpc_config["Subnets"]:
        import_name = subnet_ref["Fn::ImportValue"]
        assert "Private" in json.dumps(import_name)
        assert "Isolated" not in json.dumps(import_name)

    if with_alb:
        assert stack.alb is not None
        alb_sg_id = stack.get_logical_id(stack.alb.security_group.node.default_child)
        target_group_id = next(
            logical_id
            for logical_id, res in resources.items()
            if res["Type"] == "AWS::ElasticLoadBalancingV2::TargetGroup"
        )
        if service_sg_id is not None:
            assert service_sg_id != alb_sg_id
        template.resource_count_is("AWS::EC2::SecurityGroupIngress", 1)
        template.has_resource_properties(
            "AWS::EC2::SecurityGroupIngress",
            {
                "FromPort": container_port,
                "ToPort": container_port,
                "IpProtocol": "tcp",
                "GroupId": expected_group_id,
                "SourceSecurityGroupId": {"Fn::GetAtt": [alb_sg_id, "GroupId"]},
                "CidrIp": Match.absent(),
            },
        )
        expected_load_balancers: object = [
            {
                "ContainerName": "backend",
                "ContainerPort": container_port,
                "TargetGroupArn": {"Ref": target_group_id},
            }
        ]
    else:
        assert stack.alb is None
        template.resource_count_is("AWS::EC2::SecurityGroupIngress", 0)
        expected_load_balancers = Match.absent()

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
                    "SecurityGroups": [expected_group_id],
                }
            },
            "LoadBalancers": expected_load_balancers,
            "DeploymentConfiguration": Match.object_like(
                {
                    "DeploymentCircuitBreaker": {
                        "Enable": deployment_circuit_breaker_enabled,
                        "Rollback": deployment_circuit_breaker_rollback,
                    }
                }
            ),
        },
    )


def _assert_no_fargate_service(template: Template) -> None:
    template.resource_count_is("AWS::ECS::Service", 0)


@pytest.mark.parametrize(
    ("stack_cls", "component"),
    [
        (NetworkStack, "network"),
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
    if stack_cls is BackendStack:
        network = NetworkStack(app, config=dev_config)
        stack: BaseInfraStack = BackendStack(
            app,
            config=dev_config,
            vpc=network.vpc,
            backend_security_group=network.backend_security_group,
        )
    elif stack_cls is DatabaseStack:
        network = NetworkStack(app, config=dev_config)
        stack = DatabaseStack(
            app,
            config=dev_config,
            vpc=network.vpc,
            backend_security_group=network.backend_security_group,
        )
    else:
        stack = stack_cls(app, config=dev_config)

    assert stack.stack_name == f"sample-app-development-{component}"
    assert stack.account == "111111111111"
    assert stack.region == "us-east-1"
    assert stack.termination_protection is False

    template = Template.from_stack(stack)
    template_json = template.to_json()
    if stack_cls is NetworkStack:
        _assert_shared_vpc_layout(template)
        template.resource_count_is("AWS::EC2::SecurityGroup", 1)
        template.resource_count_is("AWS::EC2::SecurityGroupIngress", 0)
    elif stack_cls is BackendStack:
        assert isinstance(stack, BackendStack)
        assert stack.alb is not None
        assert stack.image_tag_parameter is not None
        assert stack.task_definition is not None
        assert stack.service is not None
        assert stack.service.security_group is network.backend_security_group
        template.resource_count_is("AWS::ECR::Repository", 1)
        template.resource_count_is("AWS::ECS::Cluster", 1)
        _assert_no_vpc_resources(template)
        _assert_alb_layout(template, expected_security_groups=1)
        _assert_fargate_task_definition(template)
        _assert_fargate_service(template, stack=stack, external_security_group=True)
        outputs = template_json.get("Outputs", {})
        assert "EcrRepositoryUri" in outputs
        assert "EcsClusterName" in outputs
        assert "EcsTaskDefinitionFamily" in outputs
        assert "EcsServiceName" in outputs
    elif stack_cls is DatabaseStack:
        assert isinstance(stack, DatabaseStack)
        assert stack.instance is not None
        assert stack.secret is not None
        assert stack.database_endpoint is not None
        _assert_no_vpc_resources(template)
        template.resource_count_is("AWS::RDS::DBInstance", 1)
        template.resource_count_is("AWS::RDS::DBSubnetGroup", 1)
        template.resource_count_is("AWS::SecretsManager::Secret", 1)
        template.resource_count_is("AWS::KMS::Key", 0)
        template.resource_count_is("AWS::EC2::SecurityGroup", 1)
        template.resource_count_is("AWS::EC2::SecurityGroupIngress", 1)
        assert "DatabaseEndpoint" in template_json.get("Outputs", {})
        assert "DatabaseSecretArn" in template_json.get("Outputs", {})
    else:
        assert template_json.get("Resources", {}) == {}
    metadata = template_json["Metadata"]["aws-infrastructure-template"]
    assert metadata["component"] == component
    assert metadata["contract_version"] == CONTRACT_VERSION
    assert metadata["phase"] == "initial-deployment"


def test_backend_stack_requires_shared_vpc_for_ecs(dev_config: InfrastructureConfig) -> None:
    app = cdk.App()
    with pytest.raises(ValueError, match="requires a shared vpc"):
        BackendStack(app, config=dev_config)


def test_database_stack_requires_shared_vpc_for_rds(dev_config: InfrastructureConfig) -> None:
    app = cdk.App()
    with pytest.raises(ValueError, match="requires a shared vpc"):
        DatabaseStack(app, config=dev_config)


def test_database_stack_uses_shared_vpc_and_isolated_subnet_selection(
    dev_config: InfrastructureConfig,
) -> None:
    app = cdk.App()
    network = NetworkStack(app, config=dev_config)
    db_stack = DatabaseStack(app, config=dev_config, vpc=network.vpc)

    assert db_stack.vpc is network.vpc
    assert db_stack.subnet_selection.subnet_type == ec2.SubnetType.PRIVATE_ISOLATED
    template = Template.from_stack(db_stack)
    template.resource_count_is("AWS::RDS::DBInstance", 1)
    template.resource_count_is("AWS::EC2::SecurityGroupIngress", 0)
    template.has_resource_properties(
        "AWS::RDS::DBInstance",
        {
            "Engine": "postgres",
            "PubliclyAccessible": False,
            "StorageEncrypted": True,
        },
    )


def test_database_stack_disabled_creates_no_resources() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(overrides={"database": {"enabled": False}})
    )
    app = cdk.App()
    stack = DatabaseStack(app, config=config)

    assert stack.database is None
    assert stack.instance is None
    assert stack.secret is None
    assert stack.database_endpoint is None
    assert Template.from_stack(stack).to_json().get("Resources", {}) == {}


def test_stack_resolves_account_and_region_from_env_vars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = make_config_dict()
    data.pop("aws")
    config = InfrastructureConfig.model_validate(data)

    monkeypatch.setenv(CDK_DEFAULT_ACCOUNT_ENV, "444444444444")
    monkeypatch.setenv(CDK_DEFAULT_REGION_ENV, "eu-west-2")

    app = cdk.App()
    stack = FrontendStack(app, config=config)

    assert stack.account == "444444444444"
    assert stack.region == "eu-west-2"
    assert stack.config.aws.account_id == "444444444444"
    assert stack.config.aws.region == "eu-west-2"


def test_stack_raises_validation_error_when_aws_target_unresolved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = make_config_dict()
    data.pop("aws")
    config = InfrastructureConfig.model_validate(data)

    monkeypatch.delenv(CDK_DEFAULT_ACCOUNT_ENV, raising=False)
    monkeypatch.delenv(CDK_DEFAULT_REGION_ENV, raising=False)

    app = cdk.App()
    with pytest.raises(ConfigValidationError) as exc_info:
        FrontendStack(app, config=config)
    assert any("CDK_DEFAULT_ACCOUNT" in detail for detail in exc_info.value.details)
    assert any("CDK_DEFAULT_REGION" in detail for detail in exc_info.value.details)


def test_production_stack_enables_termination_protection_and_tags(
    prod_config: InfrastructureConfig,
) -> None:
    app = cdk.App()
    network = NetworkStack(app, config=prod_config)
    stack = DatabaseStack(
        app,
        config=prod_config,
        vpc=network.vpc,
        backend_security_group=network.backend_security_group,
    )

    assert stack.stack_name == "sample-app-production-database"
    assert stack.account == "333333333333"
    assert stack.termination_protection is True
    assert stack.tags.tag_values()["Environment"] == "production"
    assert stack.tags.tag_values()["ManagedBy"] == "aws-infrastructure-template"
    assert stack.tags.tag_values()["Owner"] == "platform-team"

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::RDS::DBInstance", 1)
    template.has_resource(
        "AWS::RDS::DBInstance",
        {
            "DeletionPolicy": "Retain",
            "UpdateReplacePolicy": "Retain",
            "Properties": Match.object_like(
                {
                    "DBInstanceClass": "db.t4g.medium",
                    "MultiAZ": True,
                    "DeletionProtection": True,
                    "BackupRetentionPeriod": 14,
                    "StorageEncrypted": True,
                    "PubliclyAccessible": False,
                }
            ),
        },
    )


def test_backend_stack_with_ecr_registry() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(overrides={"registry": {"provider": "ecr"}})
    )
    app = cdk.App()
    network = NetworkStack(app, config=config)
    stack = BackendStack(app, config=config, vpc=network.vpc)

    assert stack.ecr is not None
    assert stack.vpc is network.vpc
    assert stack.ecs is not None
    assert stack.alb is not None
    assert stack.image_tag_parameter is not None
    assert stack.task_definition is not None
    assert stack.service is not None
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECR::Repository", 1)
    template.resource_count_is("AWS::ECS::Cluster", 1)
    _assert_no_vpc_resources(template)
    _assert_alb_layout(template, expected_security_groups=2)
    _assert_fargate_task_definition(template)
    _assert_fargate_service(template, stack=stack)
    template.has_resource_properties(
        "AWS::ECR::Repository",
        {
            "ImageScanningConfiguration": {"ScanOnPush": True},
            "ImageTagMutability": "IMMUTABLE",
        },
    )
    template_json = template.to_json()
    resources = template_json.get("Resources", {})
    repo_id = next(
        logical_id for logical_id, res in resources.items() if res["Type"] == "AWS::ECR::Repository"
    )
    cluster_id = next(
        logical_id for logical_id, res in resources.items() if res["Type"] == "AWS::ECS::Cluster"
    )
    service_id = next(
        logical_id for logical_id, res in resources.items() if res["Type"] == "AWS::ECS::Service"
    )
    task_def_res = next(
        res for res in resources.values() if res["Type"] == "AWS::ECS::TaskDefinition"
    )
    outputs = template_json.get("Outputs", {})
    assert "EcrRepositoryUri" in outputs
    assert {"Ref": repo_id} in outputs["EcrRepositoryUri"]["Value"]["Fn::Join"][1]
    assert outputs["EcsClusterName"]["Value"] == {"Ref": cluster_id}
    assert outputs["EcsTaskDefinitionFamily"]["Value"] == task_def_res["Properties"]["Family"]
    assert outputs["EcsServiceName"]["Value"] == {"Fn::GetAtt": [service_id, "Name"]}


def test_backend_stack_with_dockerhub_registry() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(overrides={"registry": {"provider": "dockerhub"}})
    )
    app = cdk.App()
    network = NetworkStack(app, config=config)
    stack = BackendStack(app, config=config, vpc=network.vpc)

    assert stack.ecr is None
    assert stack.vpc is network.vpc
    assert stack.ecs is not None
    assert stack.alb is not None
    assert stack.image_tag_parameter is None
    assert stack.task_definition is None
    assert stack.service is None
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECR::Repository", 0)
    template.resource_count_is("AWS::ECS::Cluster", 1)
    _assert_no_vpc_resources(template)
    _assert_alb_layout(template)
    _assert_no_fargate_task_definition(template)
    _assert_no_fargate_service(template)
    outputs = template.to_json().get("Outputs", {})
    assert "EcrRepositoryUri" not in outputs
    assert "EcsClusterName" in outputs
    assert "EcsTaskDefinitionFamily" not in outputs
    assert "EcsServiceName" not in outputs


def test_backend_stack_with_ecs_ec2_launch_type() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "deployment": {
                    "provider": "ecs",
                    "ecs": {"launch_type": "EC2"},
                }
            }
        )
    )
    app = cdk.App()
    network = NetworkStack(app, config=config)
    stack = BackendStack(app, config=config, vpc=network.vpc)

    assert stack.ecr is not None
    assert stack.vpc is network.vpc
    assert stack.ecs is not None
    assert stack.alb is not None
    assert stack.image_tag_parameter is None
    assert stack.task_definition is None
    assert stack.service is None
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECR::Repository", 1)
    template.resource_count_is("AWS::ECS::Cluster", 1)
    _assert_no_vpc_resources(template)
    _assert_alb_layout(template)
    _assert_no_fargate_task_definition(template)
    _assert_no_fargate_service(template)
    outputs = template.to_json().get("Outputs", {})
    assert "EcrRepositoryUri" in outputs
    assert "EcsClusterName" in outputs
    assert "EcsTaskDefinitionFamily" not in outputs
    assert "EcsServiceName" not in outputs


def test_backend_stack_with_default_ecs_container_port() -> None:
    config = InfrastructureConfig.model_validate(make_config_dict())
    assert config.deployment.ecs.container_port == 8000

    app = cdk.App()
    network = NetworkStack(app, config=config)
    stack = BackendStack(app, config=config, vpc=network.vpc)

    assert stack.ecr is not None
    assert stack.vpc is network.vpc
    assert stack.ecs is not None
    assert stack.alb is not None
    assert stack.image_tag_parameter is not None
    assert stack.task_definition is not None
    assert stack.service is not None
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECR::Repository", 1)
    template.resource_count_is("AWS::ECS::Cluster", 1)
    _assert_no_vpc_resources(template)
    _assert_alb_layout(template, target_port=8000, expected_security_groups=2)
    _assert_fargate_task_definition(template, container_port=8000)
    _assert_fargate_service(template, stack=stack, container_port=8000, with_alb=True)


def test_backend_stack_with_custom_ecs_container_port() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "deployment": {
                    "provider": "ecs",
                    "ecs": {"container_port": 8080},
                }
            }
        )
    )
    app = cdk.App()
    network = NetworkStack(app, config=config)
    stack = BackendStack(app, config=config, vpc=network.vpc)

    assert stack.ecr is not None
    assert stack.vpc is network.vpc
    assert stack.ecs is not None
    assert stack.alb is not None
    assert stack.image_tag_parameter is not None
    assert stack.task_definition is not None
    assert stack.service is not None
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECR::Repository", 1)
    template.resource_count_is("AWS::ECS::Cluster", 1)
    _assert_no_vpc_resources(template)
    _assert_alb_layout(template, target_port=8080, expected_security_groups=2)
    _assert_fargate_task_definition(template, container_port=8080)
    _assert_fargate_service(template, stack=stack, container_port=8080, with_alb=True)


def test_backend_stack_with_ecs_and_alb_enabled() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "deployment": {
                    "provider": "ecs",
                    "ecs": {"enable_load_balancer": True},
                }
            }
        )
    )
    app = cdk.App()
    network = NetworkStack(app, config=config)
    stack = BackendStack(app, config=config, vpc=network.vpc)

    assert stack.ecr is not None
    assert stack.vpc is network.vpc
    assert stack.ecs is not None
    assert stack.alb is not None
    assert stack.image_tag_parameter is not None
    assert stack.task_definition is not None
    assert stack.service is not None
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECR::Repository", 1)
    template.resource_count_is("AWS::ECS::Cluster", 1)
    _assert_no_vpc_resources(template)
    _assert_alb_layout(template, expected_security_groups=2)
    _assert_fargate_task_definition(template)
    _assert_fargate_service(template, stack=stack, container_port=8000, with_alb=True)


def test_backend_stack_with_ecs_and_alb_disabled() -> None:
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
    app = cdk.App()
    network = NetworkStack(app, config=config)
    stack = BackendStack(app, config=config, vpc=network.vpc)

    assert stack.ecr is not None
    assert stack.vpc is network.vpc
    assert stack.ecs is not None
    assert stack.alb is None
    assert stack.image_tag_parameter is not None
    assert stack.task_definition is not None
    assert stack.service is not None
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECR::Repository", 1)
    template.resource_count_is("AWS::ECS::Cluster", 1)
    _assert_no_vpc_resources(template)
    _assert_no_alb_resources(template, expected_security_groups=1)
    _assert_fargate_task_definition(template)
    _assert_fargate_service(template, stack=stack, container_port=8000, with_alb=False)


def test_backend_stack_with_ec2_deployment() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(overrides={"deployment": {"provider": "ec2"}})
    )
    app = cdk.App()
    stack = BackendStack(app, config=config)

    assert stack.vpc is None
    assert stack.ecs is None
    assert stack.alb is None
    assert stack.image_tag_parameter is None
    assert stack.task_definition is None
    assert stack.service is None
    assert stack.ecr is not None
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::EC2::VPC", 0)
    template.resource_count_is("AWS::EC2::Subnet", 0)
    template.resource_count_is("AWS::EC2::InternetGateway", 0)
    template.resource_count_is("AWS::EC2::NatGateway", 0)
    template.resource_count_is("AWS::ECS::Cluster", 0)
    template.resource_count_is("AWS::ECR::Repository", 1)
    _assert_no_alb_resources(template)
    _assert_no_fargate_task_definition(template)
    _assert_no_fargate_service(template)
    assert len(template.to_json().get("Resources", {})) == 1
    outputs = template.to_json().get("Outputs", {})
    assert "EcrRepositoryUri" in outputs
    assert "EcsClusterName" not in outputs
    assert "EcsTaskDefinitionFamily" not in outputs
    assert "EcsServiceName" not in outputs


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
    assert stack.alb is None
    assert stack.image_tag_parameter is None
    assert stack.task_definition is None
    assert stack.service is None
    assert stack.ecr is None
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::EC2::VPC", 0)
    template.resource_count_is("AWS::ECS::Cluster", 0)
    template.resource_count_is("AWS::ECR::Repository", 0)
    _assert_no_alb_resources(template)
    _assert_no_fargate_task_definition(template)
    _assert_no_fargate_service(template)
    assert template.to_json().get("Resources", {}) == {}
    outputs = template.to_json().get("Outputs", {})
    assert "EcrRepositoryUri" not in outputs
    assert "EcsClusterName" not in outputs
    assert "EcsTaskDefinitionFamily" not in outputs
    assert "EcsServiceName" not in outputs


def test_backend_stack_propagates_custom_container_health_check_command() -> None:
    custom_command = ["CMD-SHELL", "curl -f http://127.0.0.1:8080/livez || exit 1"]
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "backend": {
                    "health_check_path": "/readyz",
                    "health_check_command": custom_command,
                    "health_check_interval": 60,
                    "health_check_timeout": 10,
                    "health_check_retries": 5,
                    "health_check_start_period": 45,
                },
                "deployment": {
                    "provider": "ecs",
                    "ecs": {"container_port": 8080},
                },
            }
        )
    )
    app = cdk.App()
    network = NetworkStack(app, config=config)
    stack = BackendStack(app, config=config, vpc=network.vpc)

    template = Template.from_stack(stack)
    _assert_alb_layout(template, target_port=8080, expected_security_groups=2)
    _assert_fargate_task_definition(
        template,
        container_port=8080,
        health_check_path="/readyz",
        health_check_command=custom_command,
        health_check_interval=60,
        health_check_timeout=10,
        health_check_retries=5,
        health_check_start_period=45,
    )
    _assert_fargate_service(template, stack=stack, container_port=8080, with_alb=True)


def test_backend_stack_propagates_custom_health_check_path_to_default_command() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "backend": {
                    "health_check_path": "/readyz",
                    "health_check_interval": 45,
                    "health_check_timeout": 8,
                    "health_check_retries": 4,
                    "health_check_start_period": 60,
                },
                "deployment": {
                    "provider": "ecs",
                    "ecs": {"container_port": 8080},
                },
            }
        )
    )
    app = cdk.App()
    network = NetworkStack(app, config=config)
    stack = BackendStack(app, config=config, vpc=network.vpc)

    template = Template.from_stack(stack)
    _assert_alb_layout(template, target_port=8080, expected_security_groups=2)
    _assert_fargate_task_definition(
        template,
        container_port=8080,
        health_check_path="/readyz",
        health_check_interval=45,
        health_check_timeout=8,
        health_check_retries=4,
        health_check_start_period=60,
    )
    _assert_fargate_service(template, stack=stack, container_port=8080, with_alb=True)


@pytest.mark.parametrize(
    ("enabled", "rollback"),
    [
        (True, False),
        (False, False),
    ],
)
def test_backend_stack_propagates_deployment_circuit_breaker_settings(
    enabled: bool,
    rollback: bool,
) -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "deployment": {
                    "provider": "ecs",
                    "ecs": {
                        "deployment_circuit_breaker_enabled": enabled,
                        "deployment_circuit_breaker_rollback": rollback,
                    },
                }
            }
        )
    )
    app = cdk.App()
    network = NetworkStack(app, config=config)
    stack = BackendStack(app, config=config, vpc=network.vpc)

    template = Template.from_stack(stack)
    _assert_alb_layout(template, expected_security_groups=2)
    _assert_fargate_task_definition(template)
    _assert_fargate_service(
        template,
        stack=stack,
        deployment_circuit_breaker_enabled=enabled,
        deployment_circuit_breaker_rollback=rollback,
    )


def test_backend_stack_wires_secrets_manager_json_fields_into_ecs_secrets() -> None:
    app_secret_arn = (
        "arn:aws:secretsmanager:us-east-1:111111111111:secret:sample-app/development/app-AbCdEf"
    )
    db_secret_arn = (
        "arn:aws:secretsmanager:us-east-1:111111111111:secret:sample-app/development/db-GhIjKl"
    )
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "database": {
                    "enabled": True,
                    "provider": "external",
                    "database_host": "db.example.invalid",
                    "database_name": "neondb",
                    "port": 5432,
                },
                "secrets": {
                    "application_secret_arn": app_secret_arn,
                    "database_secret_arn": db_secret_arn,
                },
            }
        )
    )
    app = cdk.App()
    network = NetworkStack(app, config=config)
    stack = BackendStack(
        app,
        config=config,
        vpc=network.vpc,
        backend_security_group=network.backend_security_group,
    )

    template = Template.from_stack(stack)
    resources = template.to_json().get("Resources", {})
    task_def = next(
        resource
        for resource in resources.values()
        if resource["Type"] == "AWS::ECS::TaskDefinition"
    )
    container = task_def["Properties"]["ContainerDefinitions"][0]

    assert container["Secrets"] == [
        {"Name": "SECRET_KEY", "ValueFrom": f"{app_secret_arn}:SECRET_KEY::"},
        {"Name": "DB_USER", "ValueFrom": f"{db_secret_arn}:username::"},
        {"Name": "DB_PASSWORD", "ValueFrom": f"{db_secret_arn}:password::"},
    ]

    env_names = {entry["Name"] for entry in container.get("Environment", [])}
    assert env_names.isdisjoint({"SECRET_KEY", "DB_USER", "DB_PASSWORD"})
    assert {"Name": "DB_HOST", "Value": "db.example.invalid"} in container["Environment"]
    assert {"Name": "DB_NAME", "Value": "neondb"} in container["Environment"]
    assert {"Name": "DB_PORT", "Value": "5432"} in container["Environment"]
    assert {"Name": "DB_SSL", "Value": "true"} in container["Environment"]

    policies = [
        resource["Properties"]
        for resource in resources.values()
        if resource["Type"] == "AWS::IAM::Policy"
    ]
    granted_secret_arns = {
        statement.get("Resource")
        for policy in policies
        for statement in policy["PolicyDocument"]["Statement"]
        if statement.get("Effect") == "Allow"
        and "secretsmanager:GetSecretValue"
        in (
            statement.get("Action", [])
            if isinstance(statement.get("Action"), list)
            else [statement.get("Action")]
        )
    }
    assert app_secret_arn in granted_secret_arns
    assert db_secret_arn in granted_secret_arns


def test_backend_stack_propagates_zero_desired_count() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "deployment": {
                    "provider": "ecs",
                    "ecs": {"desired_count": 0},
                }
            }
        )
    )
    app = cdk.App()
    network = NetworkStack(app, config=config)
    stack = BackendStack(
        app,
        config=config,
        vpc=network.vpc,
        backend_security_group=network.backend_security_group,
    )

    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECS::Service", 1)
    template.has_resource_properties(
        "AWS::ECS::Service",
        {"DesiredCount": 0},
    )


def test_backend_stack_with_ecs_create_service_disabled() -> None:
    config = InfrastructureConfig.model_validate(
        make_config_dict(
            overrides={
                "deployment": {
                    "provider": "ecs",
                    "ecs": {"create_service": False},
                }
            }
        )
    )
    app = cdk.App()
    network = NetworkStack(app, config=config)
    stack = BackendStack(
        app,
        config=config,
        vpc=network.vpc,
        backend_security_group=network.backend_security_group,
    )

    assert stack.ecr is not None
    assert stack.vpc is network.vpc
    assert stack.ecs is not None
    assert stack.alb is not None
    assert stack.image_tag_parameter is not None
    assert stack.task_definition is not None
    assert stack.service is None
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::ECR::Repository", 1)
    template.resource_count_is("AWS::ECS::Cluster", 1)
    _assert_no_vpc_resources(template)
    _assert_alb_layout(template)
    _assert_fargate_task_definition(template)
    _assert_no_fargate_service(template)
    template_json = template.to_json()
    task_def_res = next(
        res
        for res in template_json.get("Resources", {}).values()
        if res["Type"] == "AWS::ECS::TaskDefinition"
    )
    outputs = template_json.get("Outputs", {})
    assert "EcrRepositoryUri" in outputs
    assert "EcsClusterName" in outputs
    assert outputs["EcsTaskDefinitionFamily"]["Value"] == task_def_res["Properties"]["Family"]
    assert "EcsServiceName" not in outputs
