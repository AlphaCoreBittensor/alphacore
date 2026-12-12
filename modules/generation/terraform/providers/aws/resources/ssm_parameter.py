from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.providers.aws import helpers
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_parameter(ctx: TemplateContext) -> ResourceInstance:
    suffix = ctx.nonce[:8]
    name = helpers.ssm_parameter_name(suffix)
    stack = helpers.stack_token(ctx.task_id, ctx.nonce)
    value = helpers.parameter_value(ctx.rng, stack)
    tier = helpers.pick_ssm_tier(ctx.rng)

    invariant = Invariant(
        resource_type="aws_ssm_parameter",
        match={
            "values.name": name,
            "values.type": "String",
            "values.value": value,
            "values.tier": tier,
            "values.tags.stack": stack,
        },
    )
    hint = f"Create an SSM parameter named {name} with tier {tier} and value {value}."
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={"parameter": {"name": name, "stack": stack}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="ssm_parameter",
            kind="SSM parameter",
            provides=("parameter",),
            builder=_build_parameter,
            base_hints=("Use a simple String parameter.",),
            weight=0.9,
            naming_rules=("starts_with", "ends_with", "exact_match"),
        )
    ]
