"""Reusable Amazon ECS Fargate service construct."""

from __future__ import annotations

import aws_cdk as cdk
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_ecs as ecs
from aws_cdk import aws_elasticloadbalancingv2 as elbv2
from constructs import Construct


class EcsFargateServiceConstruct(Construct):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        cluster: ecs.ICluster,
        task_definition: ecs.FargateTaskDefinition,
        vpc: ec2.IVpc,
        container_port: int,
        security_group: ec2.ISecurityGroup | None = None,
        alb_security_group: ec2.ISecurityGroup | None = None,
        target_group: elbv2.IApplicationTargetGroup | None = None,
        desired_count: int = 1,
        deployment_circuit_breaker_enabled: bool = True,
        deployment_circuit_breaker_rollback: bool = True,
    ) -> None:
        super().__init__(scope, construct_id)

        self.security_group: ec2.ISecurityGroup
        attached_security_group: ec2.ISecurityGroup
        is_cross_stack_sg = False
        if security_group is None:
            self.security_group = ec2.SecurityGroup(
                self,
                "SecurityGroup",
                vpc=vpc,
                description="Security group for the ECS Fargate service",
                allow_all_outbound=True,
            )
            attached_security_group = self.security_group
        else:
            self.security_group = security_group
            is_cross_stack_sg = (
                cdk.Stack.of(security_group).node.path != cdk.Stack.of(self).node.path
            )
            if is_cross_stack_sg:
                # Attach an immutable import so target_group.add_target() does not try
                # to mutate the owning stack's security group and introduce a cycle.
                attached_security_group = ec2.SecurityGroup.from_security_group_id(
                    self,
                    "ExternalSecurityGroup",
                    security_group.security_group_id,
                    mutable=False,
                )
            else:
                attached_security_group = security_group

        if alb_security_group is not None:
            if not is_cross_stack_sg:
                self.security_group.add_ingress_rule(
                    alb_security_group,
                    ec2.Port.tcp(container_port),
                    "Allow inbound traffic from the Application Load Balancer",
                )
            else:
                # Emit the rule in this construct's stack to avoid a reverse dependency
                # onto the stack owning an externally supplied security group.
                ec2.CfnSecurityGroupIngress(
                    self,
                    "AlbIngress",
                    group_id=self.security_group.security_group_id,
                    ip_protocol="tcp",
                    from_port=container_port,
                    to_port=container_port,
                    source_security_group_id=alb_security_group.security_group_id,
                    description="Allow inbound traffic from the Application Load Balancer",
                )

        self.service = ecs.FargateService(
            self,
            "Service",
            cluster=cluster,
            task_definition=task_definition,
            desired_count=desired_count,
            min_healthy_percent=0,
            vpc_subnets=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS),
            assign_public_ip=False,
            security_groups=[attached_security_group],
            circuit_breaker=ecs.DeploymentCircuitBreaker(
                enable=deployment_circuit_breaker_enabled,
                rollback=deployment_circuit_breaker_rollback,
            ),
        )

        if target_group is not None:
            target_group.add_target(
                self.service.load_balancer_target(
                    container_name="backend",
                    container_port=container_port,
                )
            )
