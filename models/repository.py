"""Pydantic models for repository state, commits, dependencies, and test runs."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from pydantic import BaseModel, Field, field_validator

SHA40_RE = re.compile(r"^[0-9a-f]{40}$")


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class CommitInfo(BaseModel):
    """Metadata describing a specific Git commit."""

    sha: str
    short_sha: str
    author_name: str
    author_email: str
    authored_date: str
    message_summary: str
    ref_requested: str | None = None
    matching_tags: list[str] = Field(default_factory=list)

    @field_validator("sha")
    @classmethod
    def validate_sha(cls, value: str) -> str:
        """Validate that the commit hash is a full 40-character hex SHA."""
        if not SHA40_RE.match(value):
            raise ValueError(f"Expected full 40-character lowercase hex SHA, got: {value!r}")
        return value


class RepoCleanStatus(BaseModel):
    """Git working tree cleanliness report."""

    is_clean: bool
    head_detached: bool
    modified_files: list[str] = Field(default_factory=list)
    staged_files: list[str] = Field(default_factory=list)
    untracked_files: list[str] = Field(default_factory=list)
    porcelain_lines: list[str] = Field(default_factory=list)


class DependencyInstallResult(BaseModel):
    """Outcome of installing target repository and test dependencies."""

    venv_path: str
    python_executable: str
    python_version: str
    install_commands: list[list[str]] = Field(default_factory=list)
    installed_packages_count: int = 0
    installed_packages: list[str] = Field(default_factory=list)
    succeeded: bool
    duration_seconds: float


class TestRunResult(BaseModel):
    """Structured result from executing a repository test suite."""

    command: list[str]
    working_directory: str
    exit_code: int
    passed_overall: bool
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    errors: int = 0
    xfailed: int = 0
    xpassed: int = 0
    total_reported: int = 0
    duration_seconds: float
    summary_line: str = ""
    stdout_tail: str = ""
    stderr_tail: str = ""
    executed_at: str = Field(default_factory=utc_now_iso)


class RepositoryMetadata(BaseModel):
    """Complete Phase 1 metadata snapshot for the pristine base repository."""

    repo_name: str
    repo_url: str
    local_path: str
    venv_path: str
    language: str
    test_runner: str
    base_commit: CommitInfo
    clean_status_after_checkout: RepoCleanStatus
    dependency_install: DependencyInstallResult
    clean_status_after_install: RepoCleanStatus
    initial_test_run: TestRunResult
    clean_status_after_tests: RepoCleanStatus
    recorded_at: str = Field(default_factory=utc_now_iso)
