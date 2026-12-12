from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.providers.aws import helpers
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_log_group(ctx: TemplateContext) -> ResourceInstance:
    suffix = ctx.nonce[:8]
    name = helpers.log_group_name(suffix)
    retention = helpers.pick_log_retention_days(ctx.rng)
    stack = helpers.stack_token(ctx.task_id, ctx.nonce)

    invariant = Invariant(
        resource_type="aws_cloudwatch_log_group",
        match={
            "values.name": name,
            "values.retention_in_days": retention,
            "values.tags.stack": stack,
        },
    )
    hint = f"Create a CloudWatch log group named {name} with tag stack={stack}."
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={"log_group": {"name": name, "stack": stack}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="cloudwatch_log_group",
            kind="CloudWatch log group",
            provides=("log_group",),
            builder=_build_log_group,
            base_hints=("Keep retention short to control cost.",),
            weight=0.9,
            naming_rules=("starts_with", "ends_with", "exact_match"),
        )
    ]
