from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_listener(ctx: TemplateContext) -> ResourceInstance:
    lb = ctx.shared.get("load_balancer")
    tg = ctx.shared.get("lb_target_group")
    if not lb or not tg:
        raise RuntimeError("load_balancer and lb_target_group capabilities are required for listener.")

    lb_name = lb.get("name")
    tg_name = tg.get("name")

    invariant = Invariant(
        resource_type="aws_lb_listener",
        match={
            "values.load_balancer_arn": lb_name,
            "values.port": 80,
            "values.protocol": "HTTP",
            "values.default_action.0.type": "forward",
            "values.default_action.0.target_group_arn": tg_name,
        },
    )
    hint = f"Add an HTTP listener on port 80 forwarding to target group {tg_name}."
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={"lb_listener": {"port": 80}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="load_balancer_listener",
            kind="load balancer listener",
            provides=("lb_listener",),
            requires=("load_balancer", "lb_target_group"),
            builder=_build_listener,
            base_hints=("Configure the listener to forward to the Lambda target group.",),
            weight=0.6,
        )
    ]
