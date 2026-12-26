from __future__ import annotations

from aws_cdk import aws_ec2 as ec2
from constructs import Construct

from aws_infrastructure_template.config.schema import NetworkConfig


class VpcConstruct(Construct):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        config: NetworkConfig | None = None,
    ) -> None:
        super().__init__(scope, construct_id)

        network_config = NetworkConfig() if config is None else config
        self.config = network_config

        az_kwargs: dict[str, object] = (
            {"availability_zones": list(network_config.availability_zones)}
            if network_config.availability_zones is not None
            else {"max_azs": network_config.max_azs}
        )

        self.vpc = ec2.Vpc(
            self,
            "Vpc",
            ip_addresses=ec2.IpAddresses.cidr(network_config.cidr),
            nat_gateways=network_config.nat_gateways,
            subnet_configuration=[
                ec2.SubnetConfiguration(
                    name="Public",
                    subnet_type=ec2.SubnetType.PUBLIC,
                    cidr_mask=network_config.public_subnet_cidr_mask,
                ),
                ec2.SubnetConfiguration(
                    name="Private",
                    subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS,
                    cidr_mask=network_config.private_subnet_cidr_mask,
                ),
                ec2.SubnetConfiguration(
                    name="Isolated",
                    subnet_type=ec2.SubnetType.PRIVATE_ISOLATED,
                    cidr_mask=network_config.isolated_subnet_cidr_mask,
                ),
            ],
            **az_kwargs,  # type: ignore[arg-type]
        )
