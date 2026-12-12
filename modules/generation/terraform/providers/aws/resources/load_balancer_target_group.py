from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.providers.aws import helpers
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_target_group(ctx: TemplateContext) -> ResourceInstance:
    suffix = ctx.nonce[:8]
    name = helpers.target_group_name(suffix)
    stack = helpers.stack_token(ctx.task_id, ctx.nonce)

    invariant = Invariant(
        resource_type="aws_lb_target_group",
        match={
            "values.name": name,
            "values.target_type": "lambda",
            "values.lambda_multi_value_headers_enabled": False,
            "values.tags.stack": stack,
        },
    )
    hint = f"Create an ALB target group named {name} using lambda target type."
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={"lb_target_group": {"name": name, "stack": stack}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="load_balancer_target_group",
            kind="load balancer target group",
            provides=("lb_target_group",),
            builder=_build_target_group,
            base_hints=("Use lambda target type for the ALB target group.",),
            weight=0.7,
            naming_rules=("starts_with", "ends_with", "exact_match"),
        )
    ]
