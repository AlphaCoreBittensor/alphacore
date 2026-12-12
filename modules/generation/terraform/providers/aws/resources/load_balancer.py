from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.providers.aws import helpers
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_load_balancer(ctx: TemplateContext) -> ResourceInstance:
    suffix = ctx.nonce[:8]
    name = helpers.load_balancer_name(suffix)
    stack = helpers.stack_token(ctx.task_id, ctx.nonce)

    invariant = Invariant(
        resource_type="aws_lb",
        match={
            "values.name": name,
            "values.internal": False,
            "values.load_balancer_type": "application",
            "values.enable_deletion_protection": False,
            "values.tags.stack": stack,
        },
    )
    hint = f"Create an internet-facing application load balancer named {name} with tag stack={stack}."
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={"load_balancer": {"name": name, "stack": stack}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="load_balancer",
            kind="application load balancer",
            provides=("load_balancer",),
            requires=("subnet", "subnet_secondary", "security_group"),
            builder=_build_load_balancer,
            base_hints=("Attach the ALB to two subnets and the provided security group.",),
            weight=0.7,
            naming_rules=("starts_with", "ends_with", "exact_match"),
        )
    ]
