import json
import random
from pathlib import Path
from dataclasses import asdict
import importlib
import sys

import pytest

from modules.generation.yaml_config import reset_yaml_config
from modules.generation.terraform.resource_templates import TemplateContext
from modules.models import Invariant
from modules.evaluation.validation.task_validator import validate_task_result


def _import_fresh(name: str):
    if name in sys.modules:
        del sys.modules[name]
    return importlib.import_module(name)


def _reset_task_bank_caches(task_bank_module) -> None:
    setattr(task_bank_module, "_TEMPLATE_CACHE", None)
    setattr(task_bank_module, "_CAPABILITY_CACHE", None)


@pytest.fixture(autouse=True)
def reset_global_caches():
    reset_yaml_config()
    yield
    reset_yaml_config()


def _write_config(tmp_path, text: str) -> Path:
    cfg = tmp_path / "task_config.yaml"
    cfg.write_text(text.strip())
    return cfg


def test_aws_single_resource_bucket_has_flexible_naming(tmp_path, monkeypatch):
    cfg = _write_config(
        tmp_path,
        """
        providers:
          aws:
            enabled: true
            task_banks:
              single_resource:
                enabled: true
                resources:
                  - s3_bucket
              composite_resource:
                enabled: false
        settings:
          repository:
            path: ./tasks
        """,
    )
    monkeypatch.setenv("ALPHACORE_CONFIG", str(cfg))
    reset_yaml_config()

    task_bank = _import_fresh("modules.generation.terraform.providers.aws.task_bank")
    _reset_task_bank_caches(task_bank)
    single_bank = _import_fresh("modules.generation.terraform.providers.aws.single_resource_bank")

    bank = single_bank._build_bank()
    task = bank.build_task("validator@example.com")
    bucket_inv = next(inv for inv in task.spec.invariants if inv.resource_type == "aws_s3_bucket")
    rule = bucket_inv.comparison_rule.get("values.bucket")
    assert rule in {"starts_with", "ends_with"}


def test_aws_composite_network_stack(tmp_path, monkeypatch):
    cfg = _write_config(
        tmp_path,
        """
        providers:
          aws:
            enabled: true
            task_banks:
              single_resource:
                enabled: false
              composite_resource:
                enabled: true
                min_resources: 3
                max_resources: 3
                families:
                  network_stack:
                    enabled: true
        settings:
          repository:
            path: ./tasks
        """,
    )
    monkeypatch.setenv("ALPHACORE_CONFIG", str(cfg))
    reset_yaml_config()

    task_bank = _import_fresh("modules.generation.terraform.providers.aws.task_bank")
    _reset_task_bank_caches(task_bank)
    composite_bank = _import_fresh("modules.generation.terraform.providers.aws.composite_resource_bank")

    bank = composite_bank._build_bank()
    task = bank.build_task("validator@example.com")
    metadata = task.spec.metadata or {}
    resource_keys = metadata.get("resource_keys", [])
    assert set(resource_keys) >= {"vpc", "subnet", "security_group"}


def test_aws_validator_accepts_basic_queue_state(tmp_path):
    invariant = Invariant(
        resource_type="aws_sqs_queue",
        match={
            "values.name": "queue-123",
            "values.message_retention_seconds": 3600,
        },
    )
    task_json = json.dumps({"task_id": "task-1", "invariants": [asdict(invariant)]})

    state = {
        "resources": [
            {
                "type": "aws_sqs_queue",
                "mode": "managed",
                "name": "queue",
                "instances": [
                    {
                        "attributes": {
                            "name": "queue-123",
                            "message_retention_seconds": 3600,
                        }
                    }
                ],
            }
        ]
    }

    state_path = tmp_path / "terraform.tfstate"
    state_path.write_text(json.dumps(state))

    result = validate_task_result(task_json, str(state_path))
    assert result.passed


def test_aws_validator_matches_listener_arns(tmp_path):
    invariant = Invariant(
        resource_type="aws_lb_listener",
        match={
            "values.load_balancer_arn": "my-alb",
            "values.port": 80,
            "values.protocol": "HTTP",
            "values.default_action.0.type": "forward",
            "values.default_action.0.target_group_arn": "my-tg",
        },
    )
    task_json = json.dumps({"task_id": "task-2", "invariants": [asdict(invariant)]})

    state = {
        "resources": [
            {
                "type": "aws_lb_listener",
                "mode": "managed",
                "name": "listener",
                "instances": [
                    {
                        "attributes": {
                            "load_balancer_arn": "arn:aws:elasticloadbalancing:us-east-1:123456789012:loadbalancer/app/my-alb/50dc6c495c0c9188",
                            "port": 80,
                            "protocol": "HTTP",
                            "default_action": [
                                {
                                    "type": "forward",
                                    "target_group_arn": "arn:aws:elasticloadbalancing:us-east-1:123456789012:targetgroup/my-tg/6d0ecf831eec9f09",
                                }
                            ],
                        }
                    }
                ],
            }
        ]
    }

    state_path = tmp_path / "terraform.tfstate"
    state_path.write_text(json.dumps(state))

    result = validate_task_result(task_json, str(state_path))
    assert result.passed


def test_aws_name_guards_reserved_prefixes(monkeypatch):
    from modules.generation.terraform.providers.aws import helpers as aws_helpers

    cases = [
        (aws_helpers.s3_bucket_name, "xn--badname", "okbucket1"),
        (aws_helpers.load_balancer_name, "internal-bad", "ok-alb1"),
        (aws_helpers.ssm_parameter_name, "awsbad", "okparam1"),
    ]

    for name_fn, reserved, valid in cases:
        sequence = iter([reserved, valid])

        def fake_random_name_with_range(*_args, **_kwargs):
            return next(sequence)

        monkeypatch.setattr(aws_helpers, "_random_name_with_range", fake_random_name_with_range)
        assert name_fn("seed") == valid


def test_aws_lb_target_group_omits_protocol():
    from modules.generation.terraform.providers.aws.resources import load_balancer_target_group

    ctx = TemplateContext(rng=random.Random(0), task_id="task-1", nonce="nonce-1", shared={})
    instance = load_balancer_target_group._build_target_group(ctx)
    invariant = instance.invariants[0]
    assert "values.protocol" not in invariant.match
    assert "values.port" not in invariant.match


def test_aws_s3_object_uses_bucket():
    from modules.generation.terraform.providers.aws.resources import s3_object

    ctx = TemplateContext(
        rng=random.Random(0),
        task_id="task-1",
        nonce="nonce-1",
        shared={"bucket": {"name": "bucket-123", "stack": "stack-1"}},
    )
    instance = s3_object._build_object(ctx)
    invariant = instance.invariants[0]
    assert invariant.match["values.bucket"] == "bucket-123"
    assert "values.key" in invariant.match


def test_aws_ec2_instance_invariants():
    from modules.generation.terraform.providers.aws.resources import ec2_instance

    ctx = TemplateContext(
        rng=random.Random(0),
        task_id="task-1",
        nonce="nonce-1",
        shared={
            "subnet": {"name": "subnet-abc", "az": "us-east-1a", "stack": "stack-1"},
            "security_group": {"name": "sg-demo", "stack": "stack-1"},
        },
    )
    instance = ec2_instance._build_instance(ctx)
    invariant = instance.invariants[0]
    assert invariant.resource_type == "aws_instance"
    assert "values.instance_type" in invariant.match
    assert "values.tags.Name" in invariant.match
    assert "values.subnet_id" in invariant.match
    assert "values.vpc_security_group_ids" in invariant.match
    assert "values.availability_zone" in invariant.match
    assert "values.root_block_device.0.volume_size" in invariant.match


def test_aws_log_group_linked_tag_and_retention():
    task_bank = _import_fresh("modules.generation.terraform.providers.aws.task_bank")
    bank = task_bank.AWSDynamicTaskBank(min_resources=1, max_resources=1, families=[])
    invariants, _hints = bank._realise_templates(
        ["ssm_parameter", "cloudwatch_log_group"], "task-1", "nonce-1", "validator@example.com"
    )

    param_inv = next(inv for inv in invariants if inv.resource_type == "aws_ssm_parameter")
    log_inv = next(inv for inv in invariants if inv.resource_type == "aws_cloudwatch_log_group")
    param_name = param_inv.match["values.name"]
    expected_retention = 7 if param_name[-1].isdigit() else 14

    assert log_inv.match["values.tags.linked"] == param_name[:4]
    assert log_inv.match["values.retention_in_days"] == expected_retention


def test_aws_s3_bucket_region_matches_vpc():
    task_bank = _import_fresh("modules.generation.terraform.providers.aws.task_bank")
    aws_helpers = _import_fresh("modules.generation.terraform.providers.aws.helpers")
    bank = task_bank.AWSDynamicTaskBank(min_resources=1, max_resources=1, families=[])
    invariants, _hints = bank._realise_templates(
        ["vpc", "s3_bucket"], "task-2", "nonce-2", "validator@example.com"
    )

    vpc_inv = next(inv for inv in invariants if inv.resource_type == "aws_vpc")
    bucket_inv = next(inv for inv in invariants if inv.resource_type == "aws_s3_bucket")
    expected_region = aws_helpers.closest_region_family(vpc_inv.match["values.tags.region"])
    assert bucket_inv.match["values.region"] == expected_region


def test_aws_region_family_tags_for_logs_and_parameters():
    task_bank = _import_fresh("modules.generation.terraform.providers.aws.task_bank")
    aws_helpers = _import_fresh("modules.generation.terraform.providers.aws.helpers")
    bank = task_bank.AWSDynamicTaskBank(min_resources=1, max_resources=1, families=[])
    invariants, _hints = bank._realise_templates(
        ["vpc", "ssm_parameter", "cloudwatch_log_group"], "task-3", "nonce-3", "validator@example.com"
    )

    vpc_inv = next(inv for inv in invariants if inv.resource_type == "aws_vpc")
    expected_region = aws_helpers.closest_region_family(vpc_inv.match["values.tags.region"])
    param_inv = next(inv for inv in invariants if inv.resource_type == "aws_ssm_parameter")
    log_inv = next(inv for inv in invariants if inv.resource_type == "aws_cloudwatch_log_group")
    assert param_inv.match["values.tags.region"] == expected_region
    assert log_inv.match["values.tags.region"] == expected_region
