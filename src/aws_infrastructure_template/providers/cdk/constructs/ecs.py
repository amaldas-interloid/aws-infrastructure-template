"""Reusable Amazon ECS cluster construct."""

from __future__ import annotations

from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_ecs as ecs
from constructs import Construct


class EcsClusterConstruct(Construct):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        vpc: ec2.IVpc,
    ) -> None:
        super().__init__(scope, construct_id)

        self.cluster = ecs.Cluster(self, "Cluster", vpc=vpc)
