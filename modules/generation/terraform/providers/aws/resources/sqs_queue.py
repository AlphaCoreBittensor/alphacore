from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.providers.aws import helpers
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_queue(ctx: TemplateContext) -> ResourceInstance:
    suffix = ctx.nonce[:8]
    name = helpers.sqs_queue_name(suffix)
    retention = helpers.pick_queue_retention_seconds(ctx.rng)
    visibility = helpers.pick_queue_visibility_timeout(ctx.rng)
    stack = helpers.stack_token(ctx.task_id, ctx.nonce)

    invariant = Invariant(
        resource_type="aws_sqs_queue",
        match={
            "values.name": name,
            "values.message_retention_seconds": retention,
            "values.visibility_timeout_seconds": visibility,
            "values.tags.stack": stack,
        },
    )
    hint = (
        f"Create an SQS queue named {name} with retention {retention}s and visibility timeout {visibility}s."
    )
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={"queue": {"name": name, "stack": stack}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="sqs_queue",
            kind="SQS queue",
            provides=("queue",),
            builder=_build_queue,
            base_hints=("Keep queue settings simple.",),
            weight=1.0,
            naming_rules=("starts_with", "ends_with", "exact_match"),
        )
    ]
