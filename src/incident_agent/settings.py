"""Trusted runtime settings. Incident content cannot select its data sources."""

import os
from pathlib import Path
import tomllib
from typing import Literal

from pydantic import Field

from .models import Model

SourceName = Literal["logs", "metrics", "pipeline", "warehouse", "audit", "iam",
                     "git", "config", "tickets", "http", "lineage", "memory"]


class Budgets(Model):
    max_steps: int = Field(default=14, ge=1, le=40)
    max_tokens: int = Field(default=72000, ge=1500, le=500000)
    max_wall_seconds: float = Field(default=30, gt=0, le=300)
    max_model_output_tokens: int = Field(default=1800, ge=256, le=5000)


class ModelSettings(Model):
    provider: Literal["mock", "replay", "openai-compatible"] = "mock"
    model: str = "gpt-5.4-mini-2026-03-17"
    endpoint: str = "https://api.openai.com/v1"
    replay_file: Path | None = None
    temperature: float | None = Field(default=0, ge=0, le=2)
    seed: int | None = 42
    send_seed: bool = True
    send_temperature: bool = True
    json_mode: bool = True
    max_output_field: Literal["max_completion_tokens", "max_tokens"] = "max_completion_tokens"
    reasoning_effort: Literal["none", "minimal", "low", "medium", "high", "xhigh"] | None = None
    input_price_per_million: float | None = Field(default=None, ge=0)
    output_price_per_million: float | None = Field(default=None, ge=0)
    cached_price_per_million: float | None = Field(default=None, ge=0)


class HTTPResource(Model):
    url: str
    kind: Literal["http", "pipeline", "tickets"] = "http"
    bearer_env: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{1,79}$")


class GCPSettings(Model):
    project: str = Field(pattern=r"^(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,20})$")
    bigquery_tables: list[str] = Field(default_factory=list)
    metric_types: list[str] = Field(default_factory=list)
    location: str = Field(default="US", pattern=r"^[A-Za-z0-9-]{2,40}$")


class Settings(Model):
    run_dir: Path = Path("runs")
    model: ModelSettings = Field(default_factory=ModelSettings)
    budgets: Budgets = Field(default_factory=Budgets)
    files: dict[SourceName, Path] = Field(default_factory=dict)
    sqlite_path: Path | None = None
    sqlite_tables: list[str] = Field(default_factory=list)
    git_repo: Path | None = None
    http: dict[str, HTTPResource] = Field(default_factory=dict)
    gcp: GCPSettings | None = None
    playbook_dir: Path | None = None
    record_replay: bool = False

    @classmethod
    def load(cls, path: Path | None) -> "Settings":
        """Load TOML and resolve input paths relative to the config file."""
        settings = cls.model_validate(tomllib.loads(path.read_text()) if path else {})
        base = path.resolve().parent if path else Path.cwd()
        settings.files = {name: base / file for name, file in settings.files.items()}
        for attr in ("git_repo", "sqlite_path", "playbook_dir"):
            if value := getattr(settings, attr):
                setattr(settings, attr, base / value)
        if settings.model.replay_file:
            settings.model.replay_file = base / settings.model.replay_file
        if root := os.getenv("AGENT_RUN_DIR"):
            settings.run_dir = Path(root)
        for var, attr in (
            ("AGENT_PROVIDER", "provider"), ("AGENT_MODEL", "model"), ("AGENT_BASE_URL", "endpoint"),
        ):
            if override := os.getenv(var):
                setattr(settings.model, attr, override)
        return cls.model_validate(settings.model_dump())
