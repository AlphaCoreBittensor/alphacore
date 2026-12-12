from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.providers.aws import helpers
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_subnet(ctx: TemplateContext, *, label: str, capability: str) -> ResourceInstance:
    vpc = ctx.shared.get("vpc")
    if not vpc:
        raise RuntimeError("vpc capability missing for subnet template.")

    suffix = f"{ctx.nonce[:6]}-{label}"
    name = helpers.subnet_name(suffix)
    region = vpc.get("region") or helpers.pick_region(ctx.rng)
    used_azs = list(ctx.shared.get("subnet_azs") or [])
    az = helpers.pick_availability_zone(region, ctx.rng)
    for _ in range(4):
        if az not in used_azs:
            break
        az = helpers.pick_availability_zone(region, ctx.rng)
    used_azs.append(az)
    ctx.shared["subnet_azs"] = used_azs
    vpc_cidr = vpc.get("cidr", "10.0.0.0/16")
    used_cidrs = list(ctx.shared.get("subnet_cidrs") or [])
    cidr = helpers.pick_subnet_cidr(vpc_cidr, ctx.rng)
    for _ in range(4):
        if cidr not in used_cidrs:
            break
        cidr = helpers.pick_subnet_cidr(vpc_cidr, ctx.rng)
    used_cidrs.append(cidr)
    ctx.shared["subnet_cidrs"] = used_cidrs
    stack = vpc.get("stack") or helpers.stack_token(ctx.task_id, ctx.nonce)

    invariant = Invariant(
        resource_type="aws_subnet",
        match={
            "values.cidr_block": cidr,
            "values.availability_zone": az,
            "values.map_public_ip_on_launch": True,
            "values.tags.Name": name,
            "values.tags.stack": stack,
        },
    )
    hint = f"Create a subnet tagged Name={name} in {az} with CIDR {cidr}."
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={capability: {"cidr": cidr, "az": az, "name": name, "stack": stack}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="subnet",
            kind="subnet",
            provides=("subnet",),
            requires=("vpc",),
            builder=lambda ctx: _build_subnet(ctx, label="primary", capability="subnet"),
            base_hints=("Keep subnet public IP mapping enabled.",),
            weight=0.8,
            naming_rules=("starts_with", "ends_with", "exact_match"),
        ),
        ResourceTemplate(
            key="subnet_secondary",
            kind="secondary subnet",
            provides=("subnet_secondary",),
            requires=("vpc",),
            builder=lambda ctx: _build_subnet(ctx, label="secondary", capability="subnet_secondary"),
            base_hints=("Provision a second subnet in a different AZ if possible.",),
            weight=0.6,
            naming_rules=("starts_with", "ends_with", "exact_match"),
        ),
    ]
