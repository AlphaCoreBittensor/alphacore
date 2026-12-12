from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_attachment(ctx: TemplateContext) -> ResourceInstance:
    tg = ctx.shared.get("lb_target_group")
    lam = ctx.shared.get("lambda")
    if not tg or not lam:
        raise RuntimeError("lb_target_group and lambda capabilities are required for attachment.")

    tg_name = tg.get("name")
    fn_name = lam.get("name")

    invariant = Invariant(
        resource_type="aws_lb_target_group_attachment",
        match={
            "values.target_group_arn": tg_name,
            "values.target_id": fn_name,
        },
    )
    hint = f"Register Lambda function {fn_name} with target group {tg_name}."
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={"lb_target_attachment": {"target_group": tg_name}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="load_balancer_target_group_attachment",
            kind="load balancer target group attachment",
            provides=("lb_target_attachment",),
            requires=("lb_target_group", "lambda"),
            builder=_build_attachment,
            base_hints=("Attach the Lambda function to the target group.",),
            weight=0.6,
        )
    ]
