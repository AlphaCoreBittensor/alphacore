"""
Task generator that uses YAML configuration to generate random tasks.

This module provides a simple API for generating Terraform tasks based on
the hierarchical configuration in task_config.yaml.
"""

from __future__ import annotations

import logging
import os
import random
from typing import Optional

from modules.generation.instructions import TaskInstructionGenerator
from modules.generation.terraform.providers.gcp.task_bank import (
    GCPDynamicTaskBank,
)
from modules.generation.terraform.providers.aws.task_bank import (
    AWSDynamicTaskBank,
)
from modules.generation.yaml_config import get_yaml_config
from modules.models import ACPolicy, ACTaskSpec, VerifyPlan
from modules.models import TerraformTask

DEFAULT_VALIDATOR_SA = os.getenv("ALPHACORE_VALIDATOR_SA", "")
LOGGER = logging.getLogger(__name__)


class TaskGenerator:
    """
    Generate random Terraform tasks based on YAML configuration.

    This generator respects the hierarchical configuration:
    - Enabled/disabled providers
    - Enabled/disabled task banks (single vs composite)
    - Enabled/disabled resources
    - Enabled/disabled composition families
    - Resource count ranges for composite tasks

    Example:
        generator = TaskGenerator()
        task_spec = generator.generate()
    """

    def __init__(
        self,
        validator_sa: Optional[str] = None,
        instruction_generator: Optional[TaskInstructionGenerator] = None,
        config_path: Optional[str] = None,
    ) -> None:
        """
        Initialize task generator.

        Args:
            validator_sa: Service account email for validator. If None, uses ALPHACORE_VALIDATOR_SA (or empty string).
            instruction_generator: Custom instruction generator. If None, creates default.
            config_path: Path to YAML config file. If None, uses auto-discovery.
        """
        self.config = get_yaml_config(config_path)
        self.validator_sa = validator_sa or DEFAULT_VALIDATOR_SA
        self.instruction_generator = instruction_generator

        # Create instruction generator based on config
        if self.instruction_generator is None:
            # Always create instruction generator - config controls enable_llm flag
            llm_config = self.config.settings.llm
            self.instruction_generator = TaskInstructionGenerator(
                model=llm_config.model,
                temperature=llm_config.temperature,
                enable_llm=llm_config.enabled,
                fallback_on_failure=llm_config.fallback_on_failure,
                llm_retries=llm_config.retries
            )

        self._system_random = random.SystemRandom()
        self._task_banks = {}  # Cache for task bank instances
        self._validate_provider_configuration()

    def generate(self, provider: Optional[str] = None) -> ACTaskSpec:
        """
        Generate a random task based on configuration.

        Args:
            provider: Cloud provider ('gcp', 'aws', 'azure'). If None, picks randomly.

        Returns:
            ACTaskSpec ready to be sent to miners.

        Raises:
            RuntimeError: If no providers or task banks are enabled.
        """
        # Pick provider
        if provider is None:
            provider = self._pick_random_provider()
        elif not self.config.is_provider_enabled(provider):
            raise ValueError(f"Provider '{provider}' is not enabled in configuration")
        elif not self._provider_has_credentials(provider):
            raise RuntimeError(f"Provider '{provider}' is not configured with credentials")

        llm_config = self.config.settings.llm
        regen_on_failure = bool(getattr(llm_config, "regen_on_failure", False))
        max_attempts = max(1, int(getattr(llm_config, "regen_max_attempts", 1) or 1))
        last_error: Optional[Exception] = None
        for attempt in range(max_attempts):
            try:
                task_bank_name = self._pick_random_task_bank(provider)
                task = self._generate_terraform_task(provider, task_bank_name)
                return self._to_ac_task_spec(task, provider)
            except Exception as exc:
                last_error = exc
                if not regen_on_failure or attempt >= max_attempts - 1:
                    raise
        if last_error:
            raise last_error
        raise RuntimeError("Task generation failed without a specific error.")

    def generate_single_resource_task(self, provider: str = "gcp") -> ACTaskSpec:
        """
        Generate a single-resource task.

        Args:
            provider: Cloud provider (default: 'gcp')

        Returns:
            ACTaskSpec with a single resource.
        """
        if not self.config.is_task_bank_enabled(provider, "single_resource"):
            raise RuntimeError(f"single_resource task bank not enabled for {provider}")

        llm_config = self.config.settings.llm
        regen_on_failure = bool(getattr(llm_config, "regen_on_failure", False))
        max_attempts = max(1, int(getattr(llm_config, "regen_max_attempts", 1) or 1))
        last_error: Optional[Exception] = None
        for attempt in range(max_attempts):
            try:
                task = self._generate_terraform_task(provider, "single_resource")
                return self._to_ac_task_spec(task, provider)
            except Exception as exc:
                last_error = exc
                if not regen_on_failure or attempt >= max_attempts - 1:
                    raise
        if last_error:
            raise last_error
        raise RuntimeError("Task generation failed without a specific error.")

    def generate_composite_task(self, provider: str = "gcp") -> ACTaskSpec:
        """
        Generate a multi-resource composite task.

        Args:
            provider: Cloud provider (default: 'gcp')

        Returns:
            ACTaskSpec with multiple related resources.
        """
        if not self.config.is_task_bank_enabled(provider, "composite_resource"):
            raise RuntimeError(f"composite_resource task bank not enabled for {provider}")

        llm_config = self.config.settings.llm
        regen_on_failure = bool(getattr(llm_config, "regen_on_failure", False))
        max_attempts = max(1, int(getattr(llm_config, "regen_max_attempts", 1) or 1))
        last_error: Optional[Exception] = None
        for attempt in range(max_attempts):
            try:
                task = self._generate_terraform_task(provider, "composite_resource")
                return self._to_ac_task_spec(task, provider)
            except Exception as exc:
                last_error = exc
                if not regen_on_failure or attempt >= max_attempts - 1:
                    raise
        if last_error:
            raise last_error
        raise RuntimeError("Task generation failed without a specific error.")

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #

    def _pick_random_provider(self) -> str:
        """Pick a random enabled provider."""
        enabled = [
            provider
            for provider in self.config.get_enabled_providers()
            if self._provider_has_credentials(provider)
        ]
        if not enabled:
            raise RuntimeError("No providers enabled in configuration with available credentials")
        return self._system_random.choice(enabled)

    def _pick_random_task_bank(self, provider: str) -> str:
        """Pick a random enabled task bank for the given provider."""
        provider_config = self.config.providers.get(provider)
        if not provider_config or not provider_config.task_banks:
            raise RuntimeError(f"No task banks configured for provider '{provider}'")

        enabled_banks = [
            name for name, bank_config in provider_config.task_banks.items()
            if bank_config.enabled
        ]

        if not enabled_banks:
            raise RuntimeError(f"No task banks enabled for provider '{provider}'")

        return self._system_random.choice(enabled_banks)

    def _get_provider_validator_sa(self, provider: str) -> str:
        provider = (provider or "").strip().lower()
        if provider == "aws":
            aws_sa = os.getenv("ALPHACORE_AWS_VALIDATOR_SA", "").strip()
            if aws_sa:
                return aws_sa
            try:
                import boto3
                sts = boto3.client("sts")
                identity = sts.get_caller_identity()
                arn = identity.get("Arn")
                if arn:
                    return arn
            except Exception:
                env_profile = (os.getenv("ALPHACORE_ENV") or "local").strip().lower()
                if env_profile != "local":
                    raise RuntimeError(
                        "ALPHACORE_AWS_VALIDATOR_SA is required for AWS tasks (or install boto3 to infer via STS)."
                    )
            return "arn:aws:iam::000000000000:user/validator"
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

    def _generate_terraform_task(self, provider: str, task_bank_name: str) -> TerraformTask:
        """Generate Terraform task using appropriate task bank."""
        # Get or create task bank
        cache_key = f"{provider}:{task_bank_name}"

        if provider == "gcp":
            if cache_key not in self._task_banks:
                self._task_banks[cache_key] = self._create_gcp_task_bank(task_bank_name)
        elif provider == "aws":
            if cache_key not in self._task_banks:
                self._task_banks[cache_key] = self._create_aws_task_bank(task_bank_name)
        else:
            raise NotImplementedError(f"Provider '{provider}' not yet implemented")

        task_bank = self._task_banks[cache_key]
        validator_sa = self._get_provider_validator_sa(provider)
        task = task_bank.build_task(validator_sa)

        # Generate instructions
        if self.instruction_generator is not None:
            instructions = self.instruction_generator.generate(
                task,
                task_name=f"{provider}_{task_bank_name}"
            )
            task.instructions = instructions
            task.spec.prompt = instructions

            # Persist the final prompt to the configured task repository.
            try:
                from modules.generation.file_repository import get_file_task_repository

                repo = get_file_task_repository(self.config.settings.repository.path)
                repo.save(task)
            except Exception:
                pass

        return task

    def _create_gcp_task_bank(self, task_bank_name: str) -> GCPDynamicTaskBank:
        """Create a GCP task bank with proper configuration."""
        bank_config = self.config.providers["gcp"].task_banks[task_bank_name]

        if task_bank_name == "single_resource":
            # Single resource tasks
            from modules.generation.terraform.providers.gcp.compositions import (
                SINGLE_RESOURCE_FAMILIES,
            )

            # Filter families based on enabled resources
            enabled_resources = self.config.get_enabled_resources("gcp", "single_resource")
            families = self._filter_families_by_resources(
                SINGLE_RESOURCE_FAMILIES,
                enabled_resources
            )

            bank = GCPDynamicTaskBank(
                min_resources=1,
                max_resources=1,
                families=families,
            )

            # Filter templates based on enabled resources
            if enabled_resources is not None:
                self._filter_bank_templates(bank, enabled_resources)

            return bank

        elif task_bank_name == "composite_resource":
            # Composite resource tasks
            from modules.generation.terraform.providers.gcp.compositions import (
                COMPOSITE_FAMILIES,
            )

            # Filter families based on configuration
            enabled_families = self.config.get_enabled_families("gcp", "composite_resource")
            families = self._filter_composite_families(
                COMPOSITE_FAMILIES,
                enabled_families
            )

            min_res, max_res = self.config.get_resource_range("gcp", "composite_resource")

            bank = GCPDynamicTaskBank(
                min_resources=min_res,
                max_resources=max_res,
                families=families,
            )

            # For composite tasks, collect all resources from enabled families
            if enabled_families is not None:
                enabled_resources = set()
                for family in families:
                    enabled_resources.update(family.mandatory)
                    enabled_resources.update(family.optional)
                self._filter_bank_templates(bank, list(enabled_resources))

            return bank

        else:
            raise ValueError(f"Unknown task bank: {task_bank_name}")

    def _create_aws_task_bank(self, task_bank_name: str) -> AWSDynamicTaskBank:
        """Create an AWS task bank with proper configuration."""
        if task_bank_name == "single_resource":
            from modules.generation.terraform.providers.aws.compositions import (
                SINGLE_RESOURCE_FAMILIES,
            )

            enabled_resources = self.config.get_enabled_resources("aws", "single_resource")
            families = self._filter_families_by_resources(
                SINGLE_RESOURCE_FAMILIES,
                enabled_resources,
            )

            bank = AWSDynamicTaskBank(
                min_resources=1,
                max_resources=1,
                families=families,
            )

            if enabled_resources is not None:
                self._filter_bank_templates(bank, enabled_resources)

            return bank

        elif task_bank_name == "composite_resource":
            from modules.generation.terraform.providers.aws.compositions import (
                COMPOSITE_FAMILIES,
            )

            enabled_families = self.config.get_enabled_families("aws", "composite_resource")
            families = self._filter_composite_families(
                COMPOSITE_FAMILIES,
                enabled_families,
            )

            min_res, max_res = self.config.get_resource_range("aws", "composite_resource")

            bank = AWSDynamicTaskBank(
                min_resources=min_res,
                max_resources=max_res,
                families=families,
            )

            if enabled_families is not None:
                enabled_resources = set()
                for family in families:
                    enabled_resources.update(family.mandatory)
                    enabled_resources.update(family.optional)
                self._filter_bank_templates(bank, list(enabled_resources))

            return bank

        else:
            raise ValueError(f"Unknown task bank: {task_bank_name}")


    def _filter_bank_templates(self, bank: GCPDynamicTaskBank, enabled_resources: list[str]) -> None:
        """Filter task bank templates to only include enabled resources."""
        enabled_set = set(enabled_resources)
        # Force template loading
        _ = bank.templates
        # Filter the loaded templates
        bank._templates = {
            key: tmpl for key, tmpl in bank._templates.items()
            if key in enabled_set
        }
        if not bank._templates:
            raise RuntimeError(
                f"No templates available after filtering. "
                f"Enabled resources: {enabled_resources}"
            )

    def _filter_families_by_resources(
        self,
        families: tuple[CompositionFamily, ...],
        enabled_resources: list[str] | None
    ) -> list[CompositionFamily]:
        """Filter families to only include those with enabled resources."""
        if enabled_resources is None:
            # None means all resources enabled
            return list(families)

        enabled_set = set(enabled_resources)
        filtered = []

        for family in families:
            # Check if all mandatory resources are enabled
            if all(res in enabled_set for res in family.mandatory):
                filtered.append(family)

        return filtered

    def _filter_composite_families(
        self,
        all_families: tuple[CompositionFamily, ...],
        enabled_family_names: list[str] | None
    ) -> list[CompositionFamily]:
        """Filter composite families based on configuration."""
        if enabled_family_names is None:
            # None means all families enabled
            return list(all_families)

        enabled_set = set(enabled_family_names)
        return [f for f in all_families if f.name in enabled_set]

    def _to_ac_task_spec(self, task: TerraformTask, provider: str) -> ACTaskSpec:
        """Convert TerraformTask to ACTaskSpec."""
        payload = task.to_dict()
        prompt = payload.get("prompt") or payload.get("task", {}).get("prompt")
        params = dict(payload)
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


# Convenience function for quick task generation
def generate_task(
    provider: Optional[str] = None,
    validator_sa: Optional[str] = None,
    config_path: Optional[str] = None,
) -> ACTaskSpec:
    """
    Generate a random task with minimal boilerplate.

    Args:
        provider: Cloud provider ('gcp', 'aws', 'azure'). If None, picks randomly.
        validator_sa: Service account email. If None, uses config setting.
        config_path: Path to YAML config. If None, uses auto-discovery.

    Returns:
        ACTaskSpec ready to send to miners.

    Example:
        task = generate_task()
        task = generate_task(provider='gcp')
        task = generate_task(validator_sa='custom@example.com')
    """
    generator = TaskGenerator(
        validator_sa=validator_sa,
        config_path=config_path,
    )
    return generator.generate(provider=provider)
