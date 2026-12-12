"""
Utility helpers and reusable building blocks for AWS Terraform tasks.
"""

from __future__ import annotations

import os
import random
import secrets
from dataclasses import dataclass
from typing import Optional, Tuple

_SYSTEM_RANDOM = random.SystemRandom()
_LOWER = "abcdefghijklmnopqrstuvwxyz"
_DIGITS = "0123456789"
_LOWER_DIGITS = _LOWER + _DIGITS
_LOWER_DIGITS_HYPHEN = _LOWER_DIGITS + "-"

# Reserved prefixes/suffixes for specific AWS resource names.
_S3_RESERVED_PREFIXES = ("xn--", "sthree-", "amzn-s3-demo-")
_S3_RESERVED_SUFFIXES = ("-s3alias", "--ol-s3", ".mrap", "--x-s3", "--table-s3")
_ALB_RESERVED_PREFIXES = ("internal-",)
_SSM_RESERVED_PREFIXES = ("aws", "ssm")

# Default commercial AWS regions (override with ALPHACORE_AWS_REGIONS).
DEFAULT_REGIONS = (
    "us-east-1",
    "us-east-2",
    "us-west-1",
    "us-west-2",
    "ca-central-1",
    "eu-west-1",
    "eu-west-2",
    "eu-west-3",
    "eu-central-1",
    "eu-central-2",
    "eu-north-1",
    "eu-south-1",
    "eu-south-2",
    "ap-northeast-1",
    "ap-northeast-2",
    "ap-northeast-3",
    "ap-southeast-1",
    "ap-southeast-2",
    "ap-southeast-3",
    "ap-southeast-4",
    "ap-south-1",
    "ap-south-2",
    "ap-east-1",
    "me-south-1",
    "me-central-1",
    "il-central-1",
    "sa-east-1",
    "af-south-1",
)

DEFAULT_AZ_SUFFIXES = ("a", "b")

VPC_CIDR_BLOCKS = (
    "10.0.0.0/16",
    "10.1.0.0/16",
    "10.2.0.0/16",
    "10.3.0.0/16",
)

SUBNET_CIDR_OFFSETS = (1, 2, 3, 4, 5, 10, 20, 30)

QUEUE_RETENTION_SECONDS = (3600, 14400, 86400)
QUEUE_VISIBILITY_TIMEOUTS = (30, 45, 60)
LOG_RETENTION_DAYS = (3, 7, 14, 30)
SSM_PARAMETER_TIERS = ("Standard",)
LAMBDA_RUNTIMES = ("python3.11", "python3.12")
LAMBDA_HANDLERS = ("index.handler", "handler.main")
LAMBDA_MEMORY_MB = (128, 256)
LAMBDA_TIMEOUTS = (5, 10, 15)
EC2_INSTANCE_TYPES = ("t3.micro",)
EC2_ROOT_VOLUME_SIZES = (8, 10)


@dataclass(frozen=True)
class SecurityGroupProfile:
    label: str
    protocol: str
    from_port: int
    to_port: int
    cidr_blocks: Tuple[str, ...] = ("0.0.0.0/0",)
    description_template: str = "Allow {label} for {token}"

    def describe(self, token: str) -> str:
        return self.description_template.format(label=self.label, token=token)


SECURITY_GROUP_PROFILES = (
    SecurityGroupProfile(label="ssh", protocol="tcp", from_port=22, to_port=22),
    SecurityGroupProfile(label="http", protocol="tcp", from_port=80, to_port=80),
    SecurityGroupProfile(label="https", protocol="tcp", from_port=443, to_port=443),
)


def new_suffix(length: int = 6) -> str:
    """Short random suffix for resource names."""
    return secrets.token_hex(max(1, length // 2))


def _csv_env(key: str) -> list[str]:
    raw = os.getenv(key, "")
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def _rng_from_seed(seed: str) -> random.Random:
    return random.Random(seed)


def _random_string(rng: random.Random, length: int, alphabet: str) -> str:
    return "".join(rng.choice(alphabet) for _ in range(length))


def _random_name(
    rng: random.Random,
    length: int,
    start_chars: str,
    body_chars: str,
    end_chars: Optional[str] = None,
) -> str:
    if length <= 0:
        raise ValueError("length must be positive")
    if length == 1:
        end_chars = end_chars or start_chars
        common = "".join(sorted(set(start_chars) & set(end_chars)))
        pool = common or start_chars
        return rng.choice(pool)
    if length == 2:
        return rng.choice(start_chars) + rng.choice(end_chars or body_chars)
    middle_len = length - 2
    return (
        rng.choice(start_chars)
        + _random_string(rng, middle_len, body_chars)
        + rng.choice(end_chars or body_chars)
    )


def _random_name_with_range(
    rng: random.Random,
    min_len: int,
    max_len: int,
    start_chars: str,
    body_chars: str,
    end_chars: Optional[str] = None,
) -> str:
    length = rng.randint(min_len, max_len)
    return _random_name(rng, length, start_chars, body_chars, end_chars)


def _has_reserved_prefix_suffix(
    name: str,
    *,
    prefixes: Tuple[str, ...] = (),
    suffixes: Tuple[str, ...] = (),
) -> bool:
    lowered = name.lower()
    if prefixes and any(lowered.startswith(prefix) for prefix in prefixes):
        return True
    if suffixes and any(lowered.endswith(suffix) for suffix in suffixes):
        return True
    return False


def _reroll_name(
    generator,
    *,
    is_invalid,
    max_attempts: int = 20,
) -> str:
    candidate = None
    for _ in range(max_attempts):
        candidate = generator()
        if not is_invalid(candidate):
            return candidate
    return candidate if candidate is not None else generator()


def stack_token(task_id: str, nonce: str) -> str:
    return f"{task_id[:6]}-{nonce[:6]}".lower()


def aws_name(rng: Optional[random.Random] = None, min_len: int = 6, max_len: int = 18) -> str:
    rng = rng or _SYSTEM_RANDOM
    return _random_name_with_range(rng, min_len, max_len, _LOWER, _LOWER_DIGITS_HYPHEN, _LOWER_DIGITS)


def s3_bucket_name(suffix: str) -> str:
    rng = _rng_from_seed(f"s3-bucket:{suffix}")
    return _reroll_name(
        lambda: _random_name_with_range(rng, 10, 20, _LOWER, _LOWER_DIGITS_HYPHEN, _LOWER_DIGITS),
        is_invalid=lambda name: _has_reserved_prefix_suffix(
            name, prefixes=_S3_RESERVED_PREFIXES, suffixes=_S3_RESERVED_SUFFIXES
        ),
    )


def sqs_queue_name(suffix: str) -> str:
    rng = _rng_from_seed(f"sqs-queue:{suffix}")
    return _random_name_with_range(rng, 8, 18, _LOWER, _LOWER_DIGITS_HYPHEN, _LOWER_DIGITS)


def sns_topic_name(suffix: str) -> str:
    rng = _rng_from_seed(f"sns-topic:{suffix}")
    return _random_name_with_range(rng, 8, 18, _LOWER, _LOWER_DIGITS_HYPHEN, _LOWER_DIGITS)


def log_group_name(suffix: str) -> str:
    rng = _rng_from_seed(f"log-group:{suffix}")
    return _random_name_with_range(rng, 8, 18, _LOWER, _LOWER_DIGITS_HYPHEN, _LOWER_DIGITS)


def ssm_parameter_name(suffix: str) -> str:
    rng = _rng_from_seed(f"ssm-parameter:{suffix}")
    return _reroll_name(
        lambda: _random_name_with_range(rng, 8, 18, _LOWER, _LOWER_DIGITS_HYPHEN, _LOWER_DIGITS),
        is_invalid=lambda name: _has_reserved_prefix_suffix(name, prefixes=_SSM_RESERVED_PREFIXES),
    )


def vpc_name(suffix: str) -> str:
    rng = _rng_from_seed(f"vpc:{suffix}")
    return _random_name_with_range(rng, 8, 16, _LOWER, _LOWER_DIGITS_HYPHEN, _LOWER_DIGITS)


def subnet_name(suffix: str) -> str:
    rng = _rng_from_seed(f"subnet:{suffix}")
    return _random_name_with_range(rng, 8, 16, _LOWER, _LOWER_DIGITS_HYPHEN, _LOWER_DIGITS)


def security_group_name(suffix: str) -> str:
    rng = _rng_from_seed(f"sg:{suffix}")
    return _random_name_with_range(rng, 8, 16, _LOWER, _LOWER_DIGITS_HYPHEN, _LOWER_DIGITS)


def iam_role_name(suffix: str) -> str:
    rng = _rng_from_seed(f"iam-role:{suffix}")
    return _random_name_with_range(rng, 8, 20, _LOWER, _LOWER_DIGITS_HYPHEN, _LOWER_DIGITS)


def lambda_function_name(suffix: str) -> str:
    rng = _rng_from_seed(f"lambda:{suffix}")
    return _random_name_with_range(rng, 8, 20, _LOWER, _LOWER_DIGITS_HYPHEN, _LOWER_DIGITS)


def load_balancer_name(suffix: str) -> str:
    rng = _rng_from_seed(f"alb:{suffix}")
    return _reroll_name(
        lambda: _random_name_with_range(rng, 8, 20, _LOWER, _LOWER_DIGITS_HYPHEN, _LOWER_DIGITS),
        is_invalid=lambda name: _has_reserved_prefix_suffix(name, prefixes=_ALB_RESERVED_PREFIXES),
    )


def target_group_name(suffix: str) -> str:
    rng = _rng_from_seed(f"tg:{suffix}")
    return _random_name_with_range(rng, 8, 20, _LOWER, _LOWER_DIGITS_HYPHEN, _LOWER_DIGITS)


def parameter_value(rng: Optional[random.Random] = None, token: str = "") -> str:
    rng = rng or _SYSTEM_RANDOM
    tail = _random_name_with_range(rng, 6, 10, _LOWER, _LOWER_DIGITS, _LOWER_DIGITS)
    prefix = f"{token}-" if token else ""
    return f"{prefix}{tail}"


def s3_object_key(suffix: str) -> str:
    rng = _rng_from_seed(f"s3-object:{suffix}")
    base = _random_name_with_range(rng, 6, 12, _LOWER, _LOWER_DIGITS_HYPHEN, _LOWER_DIGITS)
    return f"object-{base}.txt"


def ec2_instance_name(suffix: str) -> str:
    rng = _rng_from_seed(f"ec2:{suffix}")
    return _random_name_with_range(rng, 8, 18, _LOWER, _LOWER_DIGITS_HYPHEN, _LOWER_DIGITS)


def available_regions() -> Tuple[str, ...]:
    override = _csv_env("ALPHACORE_AWS_REGIONS")
    if override:
        return tuple(override)
    return DEFAULT_REGIONS


def available_az_suffixes() -> Tuple[str, ...]:
    override = _csv_env("ALPHACORE_AWS_AZ_SUFFIXES")
    if override:
        return tuple(override)
    return DEFAULT_AZ_SUFFIXES


def pick_region(rng: Optional[random.Random] = None) -> str:
    rng = rng or _SYSTEM_RANDOM
    return rng.choice(list(available_regions()))


def _region_family(region: str) -> tuple[str, int | None]:
    parts = region.split("-")
    if len(parts) < 3:
        return region, None
    suffix = parts[-1]
    try:
        suffix_num = int(suffix)
    except ValueError:
        return "-".join(parts[:-1]), None
    return "-".join(parts[:-1]), suffix_num


def closest_region_family(reference_region: str, regions: Optional[Tuple[str, ...]] = None) -> str:
    """
    Pick a deterministic sibling region within the same family (e.g., us-east-1 -> us-east-2).
    Falls back to the original region if no sibling is available.
    """
    regions = regions or available_regions()
    family, suffix = _region_family(reference_region)
    if suffix is None:
        return reference_region
    candidates = []
    for region in regions:
        fam, suf = _region_family(region)
        if fam != family or region == reference_region or suf is None:
            continue
        candidates.append((abs(suf - suffix), suf, region))
    if not candidates:
        return reference_region
    candidates.sort()
    return candidates[0][2]


def pick_availability_zone(region: str, rng: Optional[random.Random] = None) -> str:
    rng = rng or _SYSTEM_RANDOM
    suffixes = list(available_az_suffixes())
    return f"{region}{rng.choice(suffixes)}"


def pick_vpc_cidr(rng: Optional[random.Random] = None) -> str:
    rng = rng or _SYSTEM_RANDOM
    return rng.choice(VPC_CIDR_BLOCKS)


def pick_subnet_cidr(vpc_cidr: str, rng: Optional[random.Random] = None) -> str:
    rng = rng or _SYSTEM_RANDOM
    try:
        base, _mask = vpc_cidr.split("/", 1)
        octets = base.split(".")
        if len(octets) != 4:
            raise ValueError("unexpected cidr")
        third = rng.choice(SUBNET_CIDR_OFFSETS)
        return f"{octets[0]}.{octets[1]}.{third}.0/24"
    except Exception:
        return "10.0.1.0/24"


def pick_queue_retention_seconds(rng: Optional[random.Random] = None) -> int:
    rng = rng or _SYSTEM_RANDOM
    return rng.choice(QUEUE_RETENTION_SECONDS)


def pick_queue_visibility_timeout(rng: Optional[random.Random] = None) -> int:
    rng = rng or _SYSTEM_RANDOM
    return rng.choice(QUEUE_VISIBILITY_TIMEOUTS)


def pick_log_retention_days(rng: Optional[random.Random] = None) -> int:
    rng = rng or _SYSTEM_RANDOM
    return rng.choice(LOG_RETENTION_DAYS)


def pick_ssm_tier(rng: Optional[random.Random] = None) -> str:
    rng = rng or _SYSTEM_RANDOM
    return rng.choice(SSM_PARAMETER_TIERS)


def pick_security_group_profile(rng: Optional[random.Random] = None) -> SecurityGroupProfile:
    rng = rng or _SYSTEM_RANDOM
    return rng.choice(SECURITY_GROUP_PROFILES)


def pick_lambda_runtime(rng: Optional[random.Random] = None) -> str:
    rng = rng or _SYSTEM_RANDOM
    return rng.choice(LAMBDA_RUNTIMES)


def pick_lambda_handler(rng: Optional[random.Random] = None) -> str:
    rng = rng or _SYSTEM_RANDOM
    return rng.choice(LAMBDA_HANDLERS)


def pick_lambda_memory(rng: Optional[random.Random] = None) -> int:
    rng = rng or _SYSTEM_RANDOM
    return rng.choice(LAMBDA_MEMORY_MB)


def pick_lambda_timeout(rng: Optional[random.Random] = None) -> int:
    rng = rng or _SYSTEM_RANDOM
    return rng.choice(LAMBDA_TIMEOUTS)


def pick_ec2_instance_type(rng: Optional[random.Random] = None) -> str:
    rng = rng or _SYSTEM_RANDOM
    return rng.choice(EC2_INSTANCE_TYPES)


def pick_ec2_root_volume_size(rng: Optional[random.Random] = None) -> int:
    rng = rng or _SYSTEM_RANDOM
    return rng.choice(EC2_ROOT_VOLUME_SIZES)
