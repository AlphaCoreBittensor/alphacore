from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.providers.aws import helpers
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_topic(ctx: TemplateContext) -> ResourceInstance:
    suffix = ctx.nonce[:8]
    name = helpers.sns_topic_name(suffix)
    stack = helpers.stack_token(ctx.task_id, ctx.nonce)

    invariant = Invariant(
        resource_type="aws_sns_topic",
        match={
            "values.name": name,
            "values.tags.stack": stack,
        },
    )
    hint = f"Create an SNS topic named {name} with tag stack={stack}."
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={"topic": {"name": name, "stack": stack}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="sns_topic",
            kind="SNS topic",
            provides=("topic",),
            builder=_build_topic,
            base_hints=("No subscriptions are required unless explicitly requested.",),
            weight=1.0,
            naming_rules=("starts_with", "ends_with", "exact_match"),
        )
    ]
