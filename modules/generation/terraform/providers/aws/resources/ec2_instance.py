from __future__ import annotations

from modules.models import Invariant
from modules.generation.terraform.providers.aws import helpers
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)


def _build_instance(ctx: TemplateContext) -> ResourceInstance:
    subnet = ctx.shared.get("subnet")
    sg = ctx.shared.get("security_group")
    if not subnet or not sg:
        raise RuntimeError("subnet and security_group capabilities are required for EC2 instance.")

    suffix = ctx.nonce[:8]
    name = helpers.ec2_instance_name(suffix)
    instance_type = helpers.pick_ec2_instance_type(ctx.rng)
    stack = sg.get("stack") or helpers.stack_token(ctx.task_id, ctx.nonce)
    subnet_name = subnet.get("name")
    sg_name = sg.get("name")
    az = subnet.get("az") or helpers.pick_availability_zone(helpers.pick_region(ctx.rng), ctx.rng)
    root_size = helpers.pick_ec2_root_volume_size(ctx.rng)

    invariant = Invariant(
        resource_type="aws_instance",
        match={
            "values.instance_type": instance_type,
            "values.tags.Name": name,
            "values.tags.stack": stack,
            "values.subnet_id": subnet_name,
            "values.vpc_security_group_ids": sg_name,
            "values.availability_zone": az,
            "values.root_block_device.0.volume_size": root_size,
        },
    )
    hint = (
        f"Launch a small EC2 instance named {name} of type {instance_type} in subnet {subnet_name} "
        f"(AZ {az}) using security group {sg_name}. Set root volume size to {root_size} GiB and tag stack={stack}. "
        "Use a minimal Amazon Linux AMI."
    )
    return ResourceInstance(
        invariants=[invariant],
        prompt_hints=[hint],
        shared_values={"ec2_instance": {"name": name, "stack": stack}},
    )


def get_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            key="ec2_instance",
            kind="EC2 instance",
            provides=("ec2_instance",),
            requires=("subnet", "security_group"),
            builder=_build_instance,
            base_hints=("Keep the EC2 instance as small and simple as possible.",),
            weight=0.7,
            naming_rules=("starts_with", "ends_with", "exact_match"),
        )
    ]
