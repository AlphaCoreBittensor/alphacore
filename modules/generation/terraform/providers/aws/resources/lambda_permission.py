from __future__ import annotations

from modules.generation.terraform.resource_templates import ResourceTemplate


def get_templates() -> list[ResourceTemplate]:
    # Lambda resources are disabled while IAM is removed.
    return []
