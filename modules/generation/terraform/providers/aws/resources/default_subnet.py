from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.providers.aws import helpers
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_default_subnet(ctx: TemplateContext) -> ResourceInstance:
    vpc = ctx.shared.get("vpc")
    if not vpc:
        raise RuntimeError("vpc capability missing for default subnet template.")

    region = vpc.get("region") or helpers.pick_region(ctx.rng)
    az = helpers.pick_availability_zone(region, ctx.rng)
    suffix = ctx.nonce[:6]
    name = helpers.subnet_name(f"default-{suffix}")
    stack = vpc.get("stack") or helpers.stack_token(ctx.task_id, ctx.nonce)

    invariant = Invariant(
        resource_type="aws_default_subnet",
        match={
            "values.availability_zone": az,
            "values.map_public_ip_on_launch": True,
            "values.tags.Name": name,
            "values.tags.stack": stack,
            "values.tags.region": region,
        },
    )
    hint = f"Use the default subnet in {az} tagged Name={name} with stack={stack}."
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={"subnet": {"az": az, "name": name, "stack": stack, "region": region}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="default_subnet",
            kind="default subnet",
            provides=("subnet",),
            requires=("vpc",),
            builder=_build_default_subnet,
            base_hints=("Use a default subnet in the chosen region.",),
            weight=0.6,
            naming_rules=("starts_with", "ends_with", "exact_match"),
        )
    ]
