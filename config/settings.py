"""Configuration loading, validation, and logging setup for TaskForge AI."""

from __future__ import annotations

import logging
import os
import re
import sys
from pathlib import Path
from typing import Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator

ALLOWED_REPOSITORIES = frozenset(
    {
        "pallets/click",
        "colinhacks/zod",
        "open-source-parsers/jsoncpp",
    }
)

SHA40_RE = re.compile(r"^[0-9a-f]{40}$")


class ProjectConfig(BaseModel):
    """Top-level project metadata configuration."""

    name: str = "TaskForge AI"
    version: str = "0.1.0"
    phase: int = 1


class RepositoryConfig(BaseModel):
    """Target repository configuration."""

    name: str
    url: str
    local_path: str
    venv_path: str
    target_ref: str | None = None
    base_commit_sha: str | None = None
    language: str = "python"
    test_runner: str = "pytest"
    test_args: list[str] = Field(default_factory=lambda: ["-q", "-p", "no:cacheprovider"])

    @field_validator("name")
    @classmethod
    def validate_permitted_repository(cls, value: str) -> str:
        """Ensure the configured repository is one of the approved competition repos."""
        if value not in ALLOWED_REPOSITORIES:
            allowed = ", ".join(sorted(ALLOWED_REPOSITORIES))
            raise ValueError(
                f"Repository '{value}' is not permitted. Allowed repositories: {allowed}"
            )
        return value

    @field_validator("base_commit_sha")
    @classmethod
    def validate_full_sha(cls, value: str | None) -> str | None:
        """Ensure base_commit_sha, when set, is a valid 40-character hex SHA."""
        if value is not None and not SHA40_RE.match(value):
            raise ValueError(
                "base_commit_sha must be a lowercase 40-character hexadecimal Git SHA"
            )
        return value


class PathsConfig(BaseModel):
    """Workspace and output directory paths."""

    workspace: str = "workspace"
    analysis: str = "workspace/analysis"
    generated_tasks: str = "generated_tasks"
    reports: str = "reports"
    logs: str = "logs"
    prompts: str = "prompts"


class AIModelsConfig(BaseModel):
    """Per-stage AI model identifiers."""

    feature_generation: str | None = None
    implementation: str | None = None
    test_generation: str | None = None
    quality_review: str | None = None


class AIConfig(BaseModel):
    """Provider-independent AI configuration."""

    provider: str | None = None
    models: AIModelsConfig = Field(default_factory=AIModelsConfig)
    timeout_seconds: int = 120
    max_retries: int = 3


class LoggingConfig(BaseModel):
    """Structured logging configuration."""

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    file_name: str = "taskforge.log"


class AppConfig(BaseModel):
    """Root validated application configuration."""

    project_root: Path
    project: ProjectConfig = Field(default_factory=ProjectConfig)
    repository: RepositoryConfig
    paths: PathsConfig = Field(default_factory=PathsConfig)
    ai: AIConfig = Field(default_factory=AIConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)

    def resolve_path(self, relative_or_abs: str | Path) -> Path:
        """Resolve a path relative to project_root unless already absolute."""
        candidate = Path(relative_or_abs)
        if candidate.is_absolute():
            return candidate
        return (self.project_root / candidate).resolve()

    @property
    def repo_local_dir(self) -> Path:
        """Absolute path to the cloned target repository."""
        return self.resolve_path(self.repository.local_path)

    @property
    def repo_venv_dir(self) -> Path:
        """Absolute path to the isolated virtualenv for the target repository."""
        return self.resolve_path(self.repository.venv_path)

    @property
    def reports_dir(self) -> Path:
        """Absolute path to the reports directory."""
        return self.resolve_path(self.paths.reports)

    @property
    def analysis_dir(self) -> Path:
        """Absolute path to the Phase 2 repository analysis output directory."""
        return self.resolve_path(self.paths.analysis)

    @property
    def logs_dir(self) -> Path:
        """Absolute path to the logs directory."""
        return self.resolve_path(self.paths.logs)


def load_config(
    config_path: str | Path | None = None,
    env_path: str | Path | None = None,
) -> AppConfig:
    """Load configuration from config.yaml and overlay environment overrides."""
    default_root = Path(__file__).resolve().parent.parent
    resolved_config_path = (
        Path(config_path).resolve() if config_path else default_root / "config.yaml"
    )
    if not resolved_config_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {resolved_config_path}")

    project_root = resolved_config_path.parent
    resolved_env_path = Path(env_path).resolve() if env_path else project_root / ".env"
    if resolved_env_path.exists():
        load_dotenv(dotenv_path=resolved_env_path, override=False)

    with resolved_config_path.open("r", encoding="utf-8") as fh:
        raw_data = yaml.safe_load(fh) or {}

    if not isinstance(raw_data, dict):
        raise ValueError("config.yaml must contain a top-level YAML mapping")

    ai_section = raw_data.setdefault("ai", {})
    if isinstance(ai_section, dict):
        if os.getenv("AI_PROVIDER") and not ai_section.get("provider"):
            ai_section["provider"] = os.getenv("AI_PROVIDER")
        models = ai_section.setdefault("models", {})
        if isinstance(models, dict):
            env_map = {
                "feature_generation": "AI_MODEL_FEATURE_GEN",
                "implementation": "AI_MODEL_IMPLEMENTATION",
                "test_generation": "AI_MODEL_TEST_GEN",
                "quality_review": "AI_MODEL_REVIEW",
            }
            for key, env_var in env_map.items():
                env_val = os.getenv(env_var)
                if env_val and not models.get(key):
                    models[key] = env_val

    return AppConfig(project_root=project_root, **raw_data)


def setup_logging(config: AppConfig) -> logging.Logger:
    """Configure root console and file logging for TaskForge AI."""
    config.logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = config.logs_dir / config.logging.file_name

    logger = logging.getLogger("taskforge")
    logger.setLevel(getattr(logging, config.logging.level))
    logger.handlers.clear()
    logger.propagate = False

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(formatter)
    file_handler.setLevel(getattr(logging, config.logging.level))

    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setFormatter(formatter)
    stream_handler.setLevel(getattr(logging, config.logging.level))

    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
    return logger
