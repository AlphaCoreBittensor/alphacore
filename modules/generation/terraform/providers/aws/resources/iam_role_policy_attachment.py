from __future__ import annotations

from modules.generation.terraform.resource_templates import ResourceTemplate


def get_templates() -> list[ResourceTemplate]:
    # IAM resources are disabled for AWS tasks.
    return []
