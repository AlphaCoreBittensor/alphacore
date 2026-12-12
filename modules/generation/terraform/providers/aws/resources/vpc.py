from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.providers.aws import helpers
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_vpc(ctx: TemplateContext) -> ResourceInstance:
    suffix = ctx.nonce[:8]
    name = helpers.vpc_name(suffix)
    region = helpers.pick_region(ctx.rng)
    cidr = helpers.pick_vpc_cidr(ctx.rng)
    stack = helpers.stack_token(ctx.task_id, ctx.nonce)

    invariant = Invariant(
        resource_type="aws_vpc",
        match={
            "values.cidr_block": cidr,
            "values.enable_dns_support": True,
            "values.enable_dns_hostnames": True,
            "values.tags.Name": name,
            "values.tags.stack": stack,
            "values.tags.region": region,
        },
    )
    hint = f"Create a VPC tagged Name={name} with CIDR {cidr} in {region}."
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={"vpc": {"cidr": cidr, "region": region, "name": name, "stack": stack}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="vpc",
            kind="VPC",
            provides=("vpc",),
            builder=_build_vpc,
            base_hints=("Keep VPC settings minimal; enable DNS support.",),
            weight=0.9,
            naming_rules=("starts_with", "ends_with", "exact_match"),
        )
    ]
