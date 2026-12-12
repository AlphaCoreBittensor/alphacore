from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.providers.aws import helpers
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_object(ctx: TemplateContext) -> ResourceInstance:
    bucket = ctx.shared.get("bucket")
    if not bucket:
        raise RuntimeError("bucket capability missing for s3_object template.")

    bucket_name = bucket.get("name")
    stack = bucket.get("stack") or helpers.stack_token(ctx.task_id, ctx.nonce)
    key = helpers.s3_object_key(ctx.nonce[:8])
    content = f"hello-{stack}"

    invariant = Invariant(
        resource_type="aws_s3_object",
        match={
            "values.bucket": bucket_name,
            "values.key": key,
        },
    )
    hint = (
        f"Upload an object {key} to bucket {bucket_name}. Use simple inline content like '{content}'."
    )
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={"s3_object": {"key": key, "bucket": bucket_name}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="s3_object",
            kind="S3 object",
            provides=("s3_object",),
            requires=("bucket",),
            builder=_build_object,
            base_hints=("Use inline content for the S3 object rather than uploading large files.",),
            weight=0.7,
            naming_rules=("starts_with", "ends_with"),
        )
    ]
