"""
Task generation pipeline that bridges the Terraform registry with ACTaskSpecs.
"""

from __future__ import annotations

import logging
import os
import random
from typing import Dict, List, Optional

from modules.models import ACPolicy, ACTaskSpec, VerifyPlan
from modules.generation.instructions import TaskInstructionGenerator
from modules.generation.terraform.registry import terraform_task_registry
from modules.generation.yaml_config import get_yaml_config

DEFAULT_VALIDATOR_SA = os.getenv("ALPHACORE_VALIDATOR_SA", "validator@example.com")
LOGGER = logging.getLogger(__name__)


class TaskGenerationPipeline:
    """
    High-level orchestrator used by validators to generate task specs.
    """

    def __init__(
        self,
        validator_sa: Optional[str] = None,
        provider_weights: Optional[Dict[str, float]] = None,
        instruction_generator: Optional[TaskInstructionGenerator] = None,
    ) -> None:
        self.validator_sa = validator_sa or DEFAULT_VALIDATOR_SA
        self.registry = terraform_task_registry
        providers = self.registry.get_all_providers()
        if not providers:
            raise RuntimeError("No Terraform task providers registered.")
        self._validate_provider_configuration()
        self.provider_weights = self._normalise_weights(provider_weights, providers)
        if instruction_generator is not None:
            self.instruction_generator = instruction_generator
        else:
            llm_config = get_yaml_config().settings.llm
            self.instruction_generator = TaskInstructionGenerator(
                model=llm_config.model,
                temperature=llm_config.temperature,
                enable_llm=llm_config.enabled,
                fallback_on_failure=llm_config.fallback_on_failure,
                llm_retries=llm_config.retries,
            )

    def generate(self) -> ACTaskSpec:
        """
        Select a provider randomly from enabled providers, build a Terraform task, and wrap it inside ACTaskSpec.
        """
        provider = self._pick_provider()
        # Get provider-specific validator SA (ARN for AWS, email for GCP)
        validator_sa = self._get_provider_validator_sa(provider)
        task = self.registry.build_random_task(
            provider=provider,
            validator_sa=validator_sa,
            instruction_generator=self.instruction_generator,
        )
        payload = task.to_dict()
        prompt = payload.get("prompt") or payload.get("task", {}).get("prompt")
        params = dict(payload)
        # Avoid duplicating the prompt at both ACTaskSpec.prompt and params.prompt.
        params.pop("prompt", None)
        params.setdefault("kind", task.spec.kind)
        params.setdefault("task_id", task.spec.task_id)

        return ACTaskSpec(
            task_id=task.spec.task_id,
            provider=provider,
            kind=task.spec.kind,
            params=params,
            prompt=prompt,
            policy=ACPolicy(
                description="Terraform provisioning benchmark",
                max_cost="low",
                constraints={"engine": task.engine},
            ),
            verify_plan=VerifyPlan(
                kind="terraform-invariants",
                steps=[
                    "refresh terraform state",
                    "run terraform plan with no changes",
                    "assert invariants from spec.invariants",
                ],
            ),
            cost_tier="low",
        )

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #

    def _pick_provider(self) -> str:
        providers = [
            provider
            for provider in self.provider_weights.keys()
            if self._provider_has_credentials(provider)
        ]
        if not providers:
            raise RuntimeError("No configured providers have credentials available.")
        weights = [self.provider_weights.get(provider, 0.0) for provider in providers]
        if sum(weights) <= 0:
            weights = None
        return random.choices(providers, weights=weights, k=1)[0]

    def _get_provider_validator_sa(self, provider: str) -> str:
        """
        Get provider-specific validator service account identifier.
        For GCP: returns email from self.validator_sa or ALPHACORE_VALIDATOR_SA
        For AWS: returns ARN from ALPHACORE_AWS_VALIDATOR_SA or infers from credentials
        """
        if provider == "gcp":
            return self.validator_sa
        elif provider == "aws":
            # For AWS, try to get ARN from environment
            aws_sa = os.getenv("ALPHACORE_AWS_VALIDATOR_SA", "").strip()
            if aws_sa:
                return aws_sa
            # If not set, try to infer from AWS credentials using STS
            try:
                import boto3
                sts = boto3.client('sts')
                identity = sts.get_caller_identity()
                return identity.get('Arn', 'arn:aws:iam::000000000000:user/validator')
            except Exception:
                raise RuntimeError(
                    "ALPHACORE_AWS_VALIDATOR_SA is required for AWS tasks (or install boto3 to infer via STS)."
                )
        else:
            return self.validator_sa

    def _validate_provider_configuration(self) -> None:
        gcp_creds = bool(
            os.getenv("ALPHACORE_GCP_CREDS_FILE")
            or os.getenv("GOOGLE_OAUTH_ACCESS_TOKEN")
        )
        aws_creds = bool(
            os.getenv("AWS_ACCESS_KEY_ID")
            and os.getenv("AWS_SECRET_ACCESS_KEY")
        )
        gcp_sa_ready = not self._is_placeholder_validator_sa(self.validator_sa)
        aws_sa_ready = bool(os.getenv("ALPHACORE_AWS_VALIDATOR_SA"))

        gcp_status = "ready" if gcp_creds and gcp_sa_ready else (
            "missing_validator_sa" if gcp_creds else "missing_credentials"
        )
        aws_status = "ready" if aws_creds and aws_sa_ready else (
            "missing_validator_sa" if aws_creds else "missing_credentials"
        )
        try:
            LOGGER.info(
                "Provider readiness: GCP=%s (creds=%s, validator_sa=%s) "
                "AWS=%s (creds=%s, validator_sa=%s)",
                gcp_status,
                "yes" if gcp_creds else "no",
                "set" if gcp_sa_ready else "missing",
                aws_status,
                "yes" if aws_creds else "no",
                "set" if aws_sa_ready else "missing",
            )
        except Exception:
            pass
        if gcp_creds and self._is_placeholder_validator_sa(self.validator_sa):
            raise RuntimeError(
                "GCP credentials are configured but ALPHACORE_VALIDATOR_SA is missing."
            )
        if aws_creds and not os.getenv("ALPHACORE_AWS_VALIDATOR_SA"):
            raise RuntimeError(
                "AWS credentials are configured but ALPHACORE_AWS_VALIDATOR_SA is missing."
            )

    @staticmethod
    def _is_placeholder_validator_sa(value: Optional[str]) -> bool:
        sa = (value or "").strip().lower()
        return sa in {
            "",
            "validator@example.com",
            "your-validator-sa@project.iam.gserviceaccount.com",
            "task-api@alphacore.local",
            "validator@alphacore.local",
        }

    def _provider_has_credentials(self, provider: str) -> bool:
        provider = (provider or "").strip().lower()
        if provider == "gcp":
            if self._is_placeholder_validator_sa(self.validator_sa):
                return False
            return bool(
                os.getenv("ALPHACORE_GCP_CREDS_FILE")
                or os.getenv("GOOGLE_OAUTH_ACCESS_TOKEN")
            )
        if provider == "aws":
            return bool(
                os.getenv("AWS_ACCESS_KEY_ID")
                and os.getenv("AWS_SECRET_ACCESS_KEY")
            )
        return True

    @staticmethod
    def _normalise_weights(
        weights: Optional[Dict[str, float]], providers: List[str]
    ) -> Dict[str, float]:
        if not weights:
            size = len(providers)
            return {provider: 1.0 / size for provider in providers}
        positive_total = sum(max(value, 0.0) for value in weights.values())
        if positive_total <= 0:
            raise ValueError("Provider weights must include at least one positive value.")
        distribution = {
            provider: max(weights.get(provider, 0.0), 0.0) / positive_total for provider in providers
        }
        provided_sum = sum(distribution.values())
        leftover = [p for p, w in distribution.items() if w == 0.0]
        residual = max(0.0, 1.0 - provided_sum)
        if leftover and residual > 0:
            share = residual / len(leftover)
            for provider in leftover:
                distribution[provider] = share
        elif not leftover and provided_sum > 0:
            # Normalise again to counter floating-point drift when all providers were weighted.
            distribution = {provider: weight / provided_sum for provider, weight in distribution.items()}
        return distribution
