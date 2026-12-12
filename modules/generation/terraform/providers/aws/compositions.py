from __future__ import annotations

import random
from dataclasses import dataclass
from typing import List, Sequence, Tuple


@dataclass(frozen=True)
class CompositionFamily:
    """
    Simple struct describing which resource templates belong to a task family.

    - name: descriptive label for telemetry/debugging.
    - mandatory: templates that must always be present.
    - optional: templates that are sampled per-task.
    - min_optional/max_optional: bounds for how many optional templates to attach.
    """

    name: str
    mandatory: Tuple[str, ...]
    optional: Tuple[str, ...] = ()
    min_optional: int = 0
    max_optional: int | None = None

    def pick_templates(self, rng: random.Random) -> List[str]:
        selection: List[str] = list(self.mandatory)
        if not self.optional:
            return selection
        ceiling = len(self.optional) if self.max_optional is None else min(
            self.max_optional, len(self.optional)
        )
        floor = min(self.min_optional, ceiling)
        count = rng.randint(floor, ceiling) if ceiling > 0 else 0
        if count > 0:
            extras = rng.sample(self.optional, count)
            selection.extend(extras)
        return selection


SINGLE_RESOURCE_FAMILIES: Sequence[CompositionFamily] = (
    CompositionFamily("single_bucket", ("s3_bucket",)),
    CompositionFamily("single_queue", ("sqs_queue",)),
    CompositionFamily("single_topic", ("sns_topic",)),
    CompositionFamily("single_log_group", ("cloudwatch_log_group",)),
    CompositionFamily("single_parameter", ("ssm_parameter",)),
    CompositionFamily("single_vpc", ("vpc",)),
)

COMPOSITE_FAMILIES: Sequence[CompositionFamily] = (
    CompositionFamily(
        name="network_stack",
        mandatory=("vpc", "subnet", "security_group"),
    ),
    CompositionFamily(
        name="network_with_storage",
        mandatory=("vpc", "subnet", "security_group"),
        optional=("s3_bucket", "ssm_parameter", "s3_object"),
        min_optional=1,
        max_optional=3,
    ),
    CompositionFamily(
        name="messaging_delivery",
        mandatory=("sns_topic", "sqs_queue"),
        optional=("cloudwatch_log_group", "ssm_parameter"),
        min_optional=0,
        max_optional=2,
    ),
    CompositionFamily(
        name="storage_with_messaging",
        mandatory=("s3_bucket", "sns_topic"),
        optional=("sqs_queue", "cloudwatch_log_group", "s3_object"),
        min_optional=0,
        max_optional=3,
    ),
    CompositionFamily(
        name="parameterized_logging",
        mandatory=("cloudwatch_log_group", "ssm_parameter"),
        optional=("s3_bucket", "s3_object"),
        min_optional=0,
        max_optional=2,
    ),
    CompositionFamily(
        name="storage_with_object",
        mandatory=("s3_bucket", "s3_object"),
    ),
    CompositionFamily(
        name="compute_with_network",
        mandatory=("vpc", "subnet", "security_group", "ec2_instance"),
        optional=("s3_bucket", "s3_object", "ssm_parameter", "cloudwatch_log_group"),
        min_optional=1,
        max_optional=3,
    ),
    CompositionFamily(
        name="compute_with_default_network",
        mandatory=("default_vpc", "default_subnet", "security_group", "ec2_instance"),
        optional=("s3_bucket", "s3_object", "ssm_parameter", "cloudwatch_log_group"),
        min_optional=1,
        max_optional=3,
    ),
)
