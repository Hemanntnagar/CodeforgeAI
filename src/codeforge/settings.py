"""Execution settings loaded from YAML."""

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[2]


class DifficultyTarget(BaseModel):
    easy: int
    medium: int
    hard: int


class AISettings(BaseModel):
    max_retries: int = Field(ge=0)
    cache_size: int = Field(ge=0)
    disk_cache: bool


class NoveltySettings(BaseModel):
    max_regeneration_attempts: int = Field(ge=0)


class GenerationSettings(BaseModel):
    heal_retries: int = Field(ge=0)


class ValidationSettings(BaseModel):
    timeout_sec: int = Field(gt=0)
    oracle_repeats: int = Field(ge=2)
    docker_network: str
    memory_mb: int = Field(gt=0)
    cpus: int = Field(gt=0)


class HarborSettings(BaseModel):
    verifier_environment_mode: str
    schema_version: str
    agent_timeout_sec: int = Field(gt=0)
    verifier_timeout_sec: int = Field(gt=0)
    build_timeout_sec: int = Field(gt=0)


class ExecutionSettings(BaseModel):
    harbor_version: str
    tasks_per_repo: int
    difficulty_target: DifficultyTarget
    ai: AISettings
    novelty: NoveltySettings
    generation: GenerationSettings
    validation: ValidationSettings
    harbor: HarborSettings


@lru_cache
def get_settings():
    return ExecutionSettings.model_validate(
        yaml.safe_load((ROOT / "configs/execution.yaml").read_text())
    )


def repositories():
    return yaml.safe_load((ROOT / "configs/repositories.yaml").read_text())["repositories"]
