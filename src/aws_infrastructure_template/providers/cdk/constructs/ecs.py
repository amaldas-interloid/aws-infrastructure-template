"""Reusable Amazon ECS cluster construct."""

from __future__ import annotations

from aws_cdk import aws_ecs as ecs
from constructs import Construct


class EcsClusterConstruct(Construct):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
    ) -> None:
        super().__init__(scope, construct_id)

        self.cluster = ecs.CfnCluster(self, "Cluster")
