from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.providers.aws import helpers
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_security_group(ctx: TemplateContext) -> ResourceInstance:
    vpc = ctx.shared.get("vpc")
    if not vpc:
        raise RuntimeError("vpc capability missing for security group template.")

    suffix = ctx.nonce[:8]
    name = helpers.security_group_name(suffix)
    stack = vpc.get("stack") or helpers.stack_token(ctx.task_id, ctx.nonce)
    profile = helpers.pick_security_group_profile(ctx.rng)
    description = profile.describe(stack)

    invariant = Invariant(
        resource_type="aws_security_group",
        match={
            "values.name": name,
            "values.description": description,
            "values.ingress.0.from_port": profile.from_port,
            "values.ingress.0.to_port": profile.to_port,
            "values.ingress.0.protocol": profile.protocol,
            "values.ingress.0.cidr_blocks.0": profile.cidr_blocks[0],
            "values.tags.Name": name,
            "values.tags.stack": stack,
        },
    )
    hint = f"Create a security group {name} allowing {profile.label} from {profile.cidr_blocks[0]}."
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={"security_group": {"name": name, "stack": stack}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="security_group",
            kind="security group",
            provides=("security_group",),
            requires=("vpc",),
            builder=_build_security_group,
            base_hints=("Use a single ingress rule and minimal description.",),
            weight=0.8,
            naming_rules=("starts_with", "ends_with", "exact_match"),
        )
    ]
