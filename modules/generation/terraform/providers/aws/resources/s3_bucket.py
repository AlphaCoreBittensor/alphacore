from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.providers.aws import helpers
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_bucket(ctx: TemplateContext) -> ResourceInstance:
    suffix = ctx.nonce[:10]
    bucket = helpers.s3_bucket_name(suffix)
    region = helpers.pick_region(ctx.rng)
    stack = helpers.stack_token(ctx.task_id, ctx.nonce)

    invariant = Invariant(
        resource_type="aws_s3_bucket",
        match={
            "values.bucket": bucket,
            "values.region": region,
            "values.tags.stack": stack,
        },
    )
    hint = f"Provision an S3 bucket named {bucket} with tag stack={stack}."
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={"bucket": {"name": bucket, "region": region, "stack": stack}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="s3_bucket",
            kind="S3 bucket",
            provides=("bucket",),
            builder=_build_bucket,
            base_hints=("Keep bucket configuration minimal and cost-conscious.",),
            weight=1.1,
            naming_rules=("starts_with", "ends_with"),
        )
    ]
