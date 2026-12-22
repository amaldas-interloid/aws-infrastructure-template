"""Standalone, reusable AWS infrastructure generator."""

from aws_infrastructure_template.contracts.version import (
    CONFIG_SCHEMA_VERSION,
    CONTRACT_VERSION,
    PACKAGE_VERSION,
)

__all__ = [
    "CONFIG_SCHEMA_VERSION",
    "CONTRACT_VERSION",
    "PACKAGE_VERSION",
]
__version__ = PACKAGE_VERSION
