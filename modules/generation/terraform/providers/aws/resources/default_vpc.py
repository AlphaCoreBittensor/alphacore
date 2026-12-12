from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.providers.aws import helpers
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_default_vpc(ctx: TemplateContext) -> ResourceInstance:
    suffix = ctx.nonce[:8]
    name = helpers.vpc_name(suffix)
    region = helpers.pick_region(ctx.rng)
    stack = helpers.stack_token(ctx.task_id, ctx.nonce)

    invariant = Invariant(
        resource_type="aws_default_vpc",
        match={
            "values.tags.Name": name,
            "values.tags.stack": stack,
            "values.tags.region": region,
        },
    )
    hint = (
        f"Use the default VPC in region {region} and tag it Name={name} with stack={stack}."
    )
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={"vpc": {"region": region, "name": name, "stack": stack, "default": True}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="default_vpc",
            kind="default VPC",
            provides=("vpc",),
            builder=_build_default_vpc,
            base_hints=("Use the region's default VPC rather than creating a new one.",),
            weight=0.6,
            naming_rules=("starts_with", "ends_with", "exact_match"),
        )
    ]
