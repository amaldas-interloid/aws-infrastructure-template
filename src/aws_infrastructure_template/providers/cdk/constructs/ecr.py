"""Reusable Amazon ECR repository construct."""

from __future__ import annotations

from aws_cdk import aws_ecr as ecr
from constructs import Construct

from aws_infrastructure_template.config.schema import EcrConfig, EcrImageTagMutability

_TAG_MUTABILITY_MAP: dict[EcrImageTagMutability, ecr.TagMutability] = {
    "IMMUTABLE": ecr.TagMutability.IMMUTABLE,
    "MUTABLE": ecr.TagMutability.MUTABLE,
}


class EcrRepositoryConstruct(Construct):

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        config: EcrConfig,
    ) -> None:
        super().__init__(scope, construct_id)
        self.config = config

        self.repository = ecr.Repository(
            self,
            "Repository",
            image_scan_on_push=config.scan_on_push,
            image_tag_mutability=_TAG_MUTABILITY_MAP[config.image_tag_mutability],
        )
