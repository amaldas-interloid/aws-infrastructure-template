"""Reusable Amazon RDS PostgreSQL database construct."""

from __future__ import annotations

from aws_cdk import Duration, RemovalPolicy
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_rds as rds
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

from aws_infrastructure_template.config.schema import DatabaseConfig, EnvironmentName

_SUPPORTED_STORAGE_TYPES: dict[str, rds.StorageType] = {
    "gp2": rds.StorageType.GP2,
    "gp3": rds.StorageType.GP3,
}

_POSTGRES_MAJOR_ENGINE_VERSIONS: dict[str, rds.PostgresEngineVersion] = {
    "10": rds.PostgresEngineVersion.VER_10,
    "11": rds.PostgresEngineVersion.VER_11,
    "12": rds.PostgresEngineVersion.VER_12,
    "13": rds.PostgresEngineVersion.VER_13,
    "14": rds.PostgresEngineVersion.VER_14,
    "15": rds.PostgresEngineVersion.VER_15,
    "16": rds.PostgresEngineVersion.VER_16,
    "17": rds.PostgresEngineVersion.VER_17,
    "18": rds.PostgresEngineVersion.VER_18,
}


def _resolve_postgres_engine_version(version: str) -> rds.PostgresEngineVersion:
    resolved = _POSTGRES_MAJOR_ENGINE_VERSIONS.get(version)
    if resolved is None:
        supported = ", ".join(sorted(_POSTGRES_MAJOR_ENGINE_VERSIONS, key=int))
        raise ValueError(
            f"Unsupported PostgreSQL engine_version {version!r}. "
            f"Supported major versions in installed aws-cdk-lib: {supported}."
        )
    return resolved


def _resolve_storage_type(storage_type: str) -> rds.StorageType:
    if storage_type in {"io1", "io2"}:
        raise ValueError(
            f"RDS storage_type {storage_type!r} is not supported yet because IOPS "
            "configuration is not implemented. Use 'gp2' or 'gp3'."
        )
    resolved = _SUPPORTED_STORAGE_TYPES.get(storage_type)
    if resolved is None:
        raise ValueError(
            f"Unsupported RDS storage_type {storage_type!r}. Only 'gp2' and 'gp3' are supported."
        )
    return resolved


def _resolve_instance_type(instance_class: str) -> ec2.InstanceType:
    if not instance_class.startswith("db."):
        raise ValueError(
            f"Invalid RDS instance_class {instance_class!r}; expected format 'db.<class>.<size>'."
        )
    return ec2.InstanceType(instance_class.removeprefix("db."))


class DatabaseConstruct(Construct):
    """Amazon RDS PostgreSQL instance placed in private isolated subnets."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        config: DatabaseConfig,
        environment: EnvironmentName,
        vpc: ec2.IVpc,
        backend_security_group: ec2.ISecurityGroup | None = None,
    ) -> None:
        super().__init__(scope, construct_id)

        if config.provider != "rds":
            raise ValueError(
                f"Unsupported database provider {config.provider!r}; only 'rds' is supported."
            )
        if config.engine != "postgres":
            raise ValueError(
                f"Unsupported database engine {config.engine!r}; "
                "only 'postgres' is supported in this implementation."
            )
        if config.publicly_accessible:
            raise ValueError(
                "RDS publicly_accessible=True is not supported; "
                "database instances must remain private."
            )
        if not config.encryption_at_rest:
            raise ValueError(
                "RDS encryption_at_rest=False is not supported; storage encryption must be enabled."
            )

        engine_version = _resolve_postgres_engine_version(config.engine_version)
        storage_type = _resolve_storage_type(config.storage_type)
        instance_type = _resolve_instance_type(config.instance_class)

        self.config = config
        self.environment = environment
        self.component_name = "database"
        self.subnet_selection = ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_ISOLATED)

        self.security_group = ec2.SecurityGroup(
            self,
            "SecurityGroup",
            vpc=vpc,
            description="Security group for the RDS PostgreSQL database",
            allow_all_outbound=False,
        )
        self.backend_ingress_rule: ec2.CfnSecurityGroupIngress | None
        if backend_security_group is not None:
            self.backend_ingress_rule = ec2.CfnSecurityGroupIngress(
                self,
                "BackendIngress",
                group_id=self.security_group.security_group_id,
                ip_protocol="tcp",
                from_port=config.port,
                to_port=config.port,
                source_security_group_id=backend_security_group.security_group_id,
                description="Allow inbound PostgreSQL traffic from the ECS backend service",
            )
        else:
            self.backend_ingress_rule = None

        if environment == "production":
            self.security_group.apply_removal_policy(RemovalPolicy.RETAIN)
            if self.backend_ingress_rule is not None:
                self.backend_ingress_rule.apply_removal_policy(RemovalPolicy.RETAIN)

        self.credentials = rds.Credentials.from_generated_secret("postgres")
        self.instance = rds.DatabaseInstance(
            self,
            "Instance",
            engine=rds.DatabaseInstanceEngine.postgres(version=engine_version),
            instance_type=instance_type,
            vpc=vpc,
            vpc_subnets=self.subnet_selection,
            security_groups=[self.security_group],
            database_name=config.database_name,
            port=config.port,
            credentials=self.credentials,
            allocated_storage=config.allocated_storage_gib,
            max_allocated_storage=config.max_allocated_storage_gib,
            storage_type=storage_type,
            storage_encrypted=True,
            backup_retention=Duration.days(config.backup_retention_days),
            multi_az=config.multi_az,
            publicly_accessible=False,
            deletion_protection=config.deletion_protection,
            removal_policy=(
                RemovalPolicy.RETAIN if environment == "production" else RemovalPolicy.DESTROY
            ),
        )
        self.secret = self.instance.secret
        if self.secret is not None and environment == "production":
            # self.instance.secret is a SecretTargetAttachment wrapper; apply RETAIN
            # directly to the underlying CfnSecret so generated master credentials
            # survive stack deletion/replacement while SecretTargetAttachment stays
            # at CloudFormation default Delete (clean metadata detach).
            secret_construct = self.instance.node.try_find_child("Secret")
            if secret_construct is None or not isinstance(
                secret_construct.node.default_child, secretsmanager.CfnSecret
            ):
                raise RuntimeError(
                    "Unable to locate underlying AWS::SecretsManager::Secret resource "
                    "to apply production RemovalPolicy.RETAIN."
                )
            secret_construct.node.default_child.apply_removal_policy(RemovalPolicy.RETAIN)
