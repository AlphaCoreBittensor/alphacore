from __future__ import annotations

import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from modules.models import ACTaskSpec


def _import_server_module(monkeypatch: pytest.MonkeyPatch):
    """Import API server in isolation (without heavy package side effects)."""
    if "bittensor" not in sys.modules:
        bt_stub = SimpleNamespace(
            logging=SimpleNamespace(
                info=lambda *args, **kwargs: None,
                error=lambda *args, **kwargs: None,
            )
        )
        monkeypatch.setitem(sys.modules, "bittensor", bt_stub)

    # Avoid importing subnet.validator package __init__ and config side effects.
    subnet_pkg = ModuleType("subnet")
    subnet_pkg.__path__ = []  # type: ignore[attr-defined]
    validator_pkg = ModuleType("subnet.validator")
    validator_pkg.__path__ = []  # type: ignore[attr-defined]
    api_pkg = ModuleType("subnet.validator.api")
    api_pkg.__path__ = []  # type: ignore[attr-defined]
    config_mod = ModuleType("subnet.validator.config")
    config_mod.HTTP_HOST = "0.0.0.0"
    config_mod.HTTP_PORT = 8000
    monkeypatch.setitem(sys.modules, "subnet", subnet_pkg)
    monkeypatch.setitem(sys.modules, "subnet.validator", validator_pkg)
    monkeypatch.setitem(sys.modules, "subnet.validator.api", api_pkg)
    monkeypatch.setitem(sys.modules, "subnet.validator.config", config_mod)

    # Stub modules.generation so importing server.py does not load registry config.
    generation_stub = ModuleType("modules.generation")

    class _DefaultPipeline:
        def __init__(self, validator_sa: str):
            self.validator_sa = validator_sa

        def generate(self) -> ACTaskSpec:
            raise NotImplementedError("test should monkeypatch TaskGenerationPipeline")

    generation_stub.TaskGenerationPipeline = _DefaultPipeline
    monkeypatch.setitem(sys.modules, "modules.generation", generation_stub)

    server_path = (
        Path(__file__).resolve().parents[2]
        / "subnet"
        / "validator"
        / "api"
        / "server.py"
    )
    module_name = f"task_generation_api_server_test_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(module_name, server_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Failed to load module spec for {server_path}")
    module = importlib.util.module_from_spec(spec)
    # Pydantic model resolution needs the module present in sys.modules.
    monkeypatch.setitem(sys.modules, module_name, module)
    spec.loader.exec_module(module)
    return module


class _PipelineSuccess:
    def __init__(self, validator_sa: str):
        self.validator_sa = validator_sa
        self._counter = 0

    def generate(self) -> ACTaskSpec:
        self._counter += 1
        idx = self._counter
        return ACTaskSpec(
            task_id=f"task-{idx}",
            provider="gcp",
            kind="terraform",
            params={"seq": idx},
            prompt=f"Prompt {idx}",
        )


class _PipelineRaisesOnGenerate:
    def __init__(self, validator_sa: str):
        self.validator_sa = validator_sa

    def generate(self) -> ACTaskSpec:
        raise RuntimeError("boom from generate")


class _PipelineFailsInit:
    def __init__(self, validator_sa: str):
        raise RuntimeError("boom from startup")


def test_health_and_generate_task_happy_path(monkeypatch: pytest.MonkeyPatch):
    server = _import_server_module(monkeypatch)
    monkeypatch.setattr(server, "TaskGenerationPipeline", _PipelineSuccess)

    app = server.create_app()
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        body = health.json()
        assert body["status"] == "healthy"
        assert body["pipeline_ready"] is True
        assert isinstance(body["timestamp"], str)

        generated = client.get("/generate-task")
        assert generated.status_code == 200
        payload = generated.json()
        assert payload["task_id"] == "task-1"
        assert payload["provider"] == "gcp"
        assert payload["kind"] == "terraform"
        assert payload["params"]["seq"] == 1


def test_generate_tasks_include_details_false(monkeypatch: pytest.MonkeyPatch):
    server = _import_server_module(monkeypatch)
    monkeypatch.setattr(server, "TaskGenerationPipeline", _PipelineSuccess)

    app = server.create_app()
    with TestClient(app) as client:
        resp = client.post(
            "/generate-tasks",
            json={"count": 2, "include_details": False},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        assert body["count"] == 2
        assert body["message"] == "Generated 2 tasks"
        assert body["tasks"] == [{"task_id": "task-1"}, {"task_id": "task-2"}]


def test_generate_tasks_include_details_true(monkeypatch: pytest.MonkeyPatch):
    server = _import_server_module(monkeypatch)
    monkeypatch.setattr(server, "TaskGenerationPipeline", _PipelineSuccess)

    app = server.create_app()
    with TestClient(app) as client:
        resp = client.post(
            "/generate-tasks",
            json={"count": 2, "include_details": True},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["count"] == 2
        assert len(body["tasks"]) == 2
        assert body["tasks"][0]["task_id"] == "task-1"
        assert body["tasks"][0]["provider"] == "gcp"
        assert body["tasks"][1]["task_id"] == "task-2"


@pytest.mark.parametrize("count", [0, 101])
def test_generate_tasks_count_bounds(monkeypatch: pytest.MonkeyPatch, count: int):
    server = _import_server_module(monkeypatch)
    monkeypatch.setattr(server, "TaskGenerationPipeline", _PipelineSuccess)

    app = server.create_app()
    with TestClient(app) as client:
        resp = client.post("/generate-tasks", json={"count": count})
        assert resp.status_code == 400
        assert resp.json()["detail"] == "Count must be between 1 and 100"


def test_tasks_batch_bounds_and_success(monkeypatch: pytest.MonkeyPatch):
    server = _import_server_module(monkeypatch)
    monkeypatch.setattr(server, "TaskGenerationPipeline", _PipelineSuccess)

    app = server.create_app()
    with TestClient(app) as client:
        too_small = client.get("/tasks/batch?batch_size=0")
        assert too_small.status_code == 400
        assert too_small.json()["detail"] == "batch_size must be between 1 and 50"

        too_large = client.get("/tasks/batch?batch_size=51")
        assert too_large.status_code == 400
        assert too_large.json()["detail"] == "batch_size must be between 1 and 50"

        ok = client.get("/tasks/batch?batch_size=3")
        assert ok.status_code == 200
        body = ok.json()
        assert body["count"] == 3
        assert body["tasks"][0]["provider"] == "gcp"
        assert body["tasks"][0]["task_id"] == "task-1"


def test_pipeline_not_initialized_returns_503(monkeypatch: pytest.MonkeyPatch):
    server = _import_server_module(monkeypatch)
    monkeypatch.setattr(server, "TaskGenerationPipeline", _PipelineFailsInit)

    app = server.create_app()
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["pipeline_ready"] is False

        single = client.get("/generate-task")
        assert single.status_code == 503
        assert single.json()["detail"] == "Pipeline not initialized"

        many = client.post("/generate-tasks", json={"count": 1})
        assert many.status_code == 503
        assert many.json()["detail"] == "Pipeline not initialized"


def test_generate_failures_return_500(monkeypatch: pytest.MonkeyPatch):
    server = _import_server_module(monkeypatch)
    monkeypatch.setattr(server, "TaskGenerationPipeline", _PipelineRaisesOnGenerate)

    app = server.create_app()
    with TestClient(app) as client:
        single = client.get("/generate-task")
        assert single.status_code == 500
        assert "Task generation failed:" in single.json()["detail"]
        assert "boom from generate" in single.json()["detail"]

        many = client.post("/generate-tasks", json={"count": 2})
        assert many.status_code == 500
        assert "Task generation failed:" in many.json()["detail"]
        assert "boom from generate" in many.json()["detail"]
