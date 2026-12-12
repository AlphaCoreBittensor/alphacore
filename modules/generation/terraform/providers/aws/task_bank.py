from __future__ import annotations

import importlib
import pkgutil
import random
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from modules.models import Invariant, TaskSpec, TerraformTask
from modules.generation.repository import TaskRepository
from modules.generation.terraform.providers.aws import compositions
from modules.generation.terraform.resource_templates import (
    ResourceInstance,
    ResourceTemplate,
    TemplateContext,
)

RESOURCE_PACKAGE = "modules.generation.terraform.providers.aws.resources"

_TEMPLATE_CACHE: Optional[Dict[str, ResourceTemplate]] = None
_CAPABILITY_CACHE: Optional[Dict[str, List[str]]] = None


class AWSDynamicTaskBank:
    """
    Builds Terraform tasks by sampling resource templates and composing them
    into single-resource or multi-resource assignments on demand.

    Respects TaskConfig for resource-level filtering.
    """

    def __init__(
        self,
        min_resources: int = 1,
        max_resources: int = 3,
        families: Sequence[compositions.CompositionFamily] | None = None,
    ) -> None:
        if min_resources < 1:
            raise ValueError("min_resources must be at least 1.")
        if max_resources < min_resources:
            raise ValueError("max_resources must be >= min_resources.")
        self.min_resources = min_resources
        self.max_resources = max_resources
        self._system_random = random.SystemRandom()
        self._templates = None
        self._capability_map = None
        self.families = list(families or [])

        self._repository = TaskRepository(db_path=":memory:")

    @property
    def templates(self) -> Dict[str, ResourceTemplate]:
        if self._templates is None:
            global _TEMPLATE_CACHE
            if _TEMPLATE_CACHE is None:
                _TEMPLATE_CACHE = self._load_templates()
            self._templates = _TEMPLATE_CACHE
        return self._templates

    @property
    def capability_map(self) -> Dict[str, List[str]]:
        if self._capability_map is None:
            global _CAPABILITY_CACHE
            if _CAPABILITY_CACHE is None:
                _CAPABILITY_CACHE = self._build_capability_map()
            self._capability_map = _CAPABILITY_CACHE
        return self._capability_map

    def build_task(self, validator_sa: str) -> TerraformTask:
        task_id = TaskSpec.new_id()
        nonce = TaskSpec.new_nonce()
        seed_material = f"{task_id}:{nonce}"
        selection_rng = random.Random(seed_material)
        selected, resolved, family = self._select_templates(selection_rng)
        order = self._topological_order(selected, resolved)
        invariants, hints = self._realise_templates(order, task_id, nonce, validator_sa)

        resource_kinds = [self.templates[key].kind for key in order]
        kind_label = " + ".join(resource_kinds)
        metadata = {
            "resource_keys": order,
            "resource_kinds": resource_kinds,
            "hints": hints,
            "requires_validator_access": True,
        }
        if family:
            metadata["composition_family"] = family.name

        spec = TaskSpec(
            version="v0",
            task_id=task_id,
            nonce=nonce,
            kind=kind_label,
            invariants=invariants,
            metadata=metadata,
        )
        task = TerraformTask(
            engine="terraform",
            provider="aws",
            validator_sa=validator_sa,
            spec=spec,
        )

        try:
            if getattr(self, "_repository", None) is not None:
                self._repository.save(task)
        except Exception:
            pass

        return task

    def _load_templates(self) -> Dict[str, ResourceTemplate]:
        templates: Dict[str, ResourceTemplate] = {}
        package = importlib.import_module(RESOURCE_PACKAGE)
        for finder, name, ispkg in pkgutil.walk_packages(
            package.__path__, package.__name__ + "."
        ):
            if ispkg:
                continue
            module = importlib.import_module(name)
            candidates = []
            if hasattr(module, "get_templates"):
                candidates = module.get_templates() or []
            elif hasattr(module, "get_template"):
                template = module.get_template()
                candidates = [template] if template else []
            for template in candidates:
                if template.key in templates:
                    raise RuntimeError(f"Duplicate template key detected: {template.key}")
                templates[template.key] = template
        return templates

    def _build_capability_map(self) -> Dict[str, List[str]]:
        capability_map: Dict[str, List[str]] = {}
        for key, template in self.templates.items():
            for capability in template.provides:
                capability_map.setdefault(capability, []).append(key)
        return capability_map

    def _select_templates(
        self, rng: random.Random
    ) -> Tuple[Set[str], Dict[str, Dict[str, str]], compositions.CompositionFamily | None]:
        selected: Set[str] = set()
        resolved_dependencies: Dict[str, Dict[str, str]] = {}
        family = None

        if self.families:
            family = rng.choice(self.families)
            seeds = family.pick_templates(rng)
            for key in seeds:
                self._include_with_dependencies(key, selected, resolved_dependencies, rng)
        else:
            target = rng.randint(self.min_resources, self.max_resources)
            keys = list(self.templates.keys())
            while len(selected) < target:
                key = rng.choice(keys)
                self._include_with_dependencies(key, selected, resolved_dependencies, rng)
        return selected, resolved_dependencies, family

    def _include_with_dependencies(
        self,
        key: str,
        selected: Set[str],
        resolved: Dict[str, Dict[str, str]],
        rng: random.Random,
    ) -> None:
        if key in selected:
            return
        template = self.templates[key]
        dependency_map = resolved.setdefault(key, {})
        for capability in template.requires:
            provider_key = self._select_capability_provider(capability, selected, rng)
            dependency_map[capability] = provider_key
            if provider_key not in selected:
                self._include_with_dependencies(provider_key, selected, resolved, rng)
        selected.add(key)

    def _select_capability_provider(
        self, capability: str, selected: Set[str], rng: random.Random
    ) -> str:
        providers = self.capability_map.get(capability, [])
        if not providers:
            raise RuntimeError(f"No templates provide required capability '{capability}'.")
        chosen = [provider for provider in providers if provider in selected]
        if chosen:
            return chosen[0]
        return rng.choice(providers)

    def _topological_order(
        self, selected: Set[str], resolved: Dict[str, Dict[str, str]]
    ) -> List[str]:
        adjacency: Dict[str, Set[str]] = {key: set() for key in selected}
        indegree: Dict[str, int] = {key: 0 for key in selected}
        for key, dependencies in resolved.items():
            for provider in dependencies.values():
                if provider not in adjacency:
                    adjacency[provider] = set()
                    indegree[provider] = indegree.get(provider, 0)
                adjacency[provider].add(key)
                indegree[key] = indegree.get(key, 0) + 1
        ready = [node for node, degree in indegree.items() if degree == 0]
        order: List[str] = []
        while ready:
            node = ready.pop(0)
            order.append(node)
            for neighbor in adjacency.get(node, set()):
                indegree[neighbor] -= 1
                if indegree[neighbor] == 0:
                    ready.append(neighbor)
        if len(order) != len(selected):
            raise RuntimeError("Cycle detected while ordering resource templates.")
        return order

    def _realise_templates(
        self, order: List[str], task_id: str, nonce: str, validator_sa: str
    ) -> Tuple[List[Invariant], List[str]]:
        from modules.generation.terraform.resource_templates import pick_naming_rule

        shared_state: Dict[str, Dict[str, Any]] = {}
        invariants: List[Invariant] = []
        name_rule_by_token: Dict[str, str] = {}
        hints: List[str] = []
        for key in order:
            template = self.templates[key]
            scoped_seed = f"{task_id}:{nonce}:{key}"
            ctx_rng = random.Random(scoped_seed)
            ctx = TemplateContext(
                rng=ctx_rng,
                task_id=task_id,
                nonce=nonce,
                shared=shared_state,
                validator_sa=validator_sa,
            )
            instance: ResourceInstance = template.builder(ctx)

            for invariant in instance.invariants:
                if not template.naming_rules:
                    continue

                name_fields = [
                    "values.name",
                    "values.bucket",
                    "values.tags.Name",
                    "values.function_name",
                    "values.key",
                ]

                for name_field in name_fields:
                    if name_field in invariant.match:
                        rule = pick_naming_rule(template, ctx_rng)
                        invariant.comparison_rule[name_field] = rule
                        expected_name = invariant.match.get(name_field)
                        if isinstance(expected_name, str) and rule in ("starts_with", "ends_with"):
                            name_rule_by_token[expected_name] = rule
                        break

            invariants.extend(instance.invariants)
            hints.extend(template.base_hints)
            hints.extend(instance.prompt_hints)
            for capability in template.provides:
                provided_values = instance.shared_values.get(capability, {})
                shared_state[capability] = provided_values

        for invariant in invariants:
            for path, expected_value in (invariant.match or {}).items():
                if path in invariant.comparison_rule:
                    continue
                if not isinstance(expected_value, str):
                    continue
                rule = name_rule_by_token.get(expected_value)
                if rule:
                    invariant.comparison_rule[path] = rule

        # Cross-resource constraints to make prompts less templateable.
        vpc = shared_state.get("vpc") or {}
        bucket = shared_state.get("bucket") or {}
        if vpc and bucket:
            vpc_region = vpc.get("region")
            if vpc_region:
                target_region = helpers.closest_region_family(vpc_region)
                for invariant in invariants:
                    if invariant.resource_type == "aws_s3_bucket":
                        invariant.match["values.region"] = target_region
                bucket["region"] = target_region
                hints.append(
                    "Keep the S3 bucket in a nearby sibling region within the VPC's region family."
                )
                hints.append(
                    "If needed, use a provider alias to target that sibling region for the bucket."
                )
        elif bucket:
            for invariant in invariants:
                if invariant.resource_type == "aws_s3_bucket":
                    region = invariant.match.get("values.region")
                    if region:
                        hints.append(f"Place the S3 bucket in region {region}.")

        parameter = shared_state.get("parameter") or {}
        if parameter:
            param_name = parameter.get("name") or ""
            if param_name:
                linked = param_name[:4]
                retention = 7 if param_name[-1].isdigit() else 14
                vpc_region = vpc.get("region")
                target_region = helpers.closest_region_family(vpc_region) if vpc_region else None
                for invariant in invariants:
                    if invariant.resource_type == "aws_cloudwatch_log_group":
                        invariant.match["values.tags.linked"] = linked
                        invariant.match["values.retention_in_days"] = retention
                        if target_region:
                            invariant.match["values.tags.region"] = target_region
                    if invariant.resource_type == "aws_ssm_parameter" and target_region:
                        invariant.match["values.tags.region"] = target_region
                hints.append(f"Tag the CloudWatch log group with linked={linked}.")
                hints.append(
                    f"Set the CloudWatch log group retention to {retention} days based on the SSM parameter name."
                )
                if target_region:
                    hints.append(
                        "Tag logs and parameters with region=<sibling region> from the VPC's region family."
                    )
        else:
            for invariant in invariants:
                if invariant.resource_type == "aws_cloudwatch_log_group":
                    retention = invariant.match.get("values.retention_in_days")
                    if retention:
                        hints.append(f"Set the CloudWatch log group retention to {retention} days.")

        return invariants, hints
