"""Module A: Repository Manager for TaskForge AI.

Manages cloning, stable commit checkout, SHA recording, working-tree cleanliness
verification, isolated dependency installation, original test suite execution,
and metadata reporting without modifying the pristine base repository.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from typing import Iterable

from git import GitCommandError, InvalidGitRepositoryError, Repo

from config.settings import AppConfig
from models.repository import (
    CommitInfo,
    DependencyInstallResult,
    RepoCleanStatus,
    RepositoryMetadata,
    TestRunResult,
)

logger = logging.getLogger("taskforge.repository_manager")

_SUMMARY_COUNT_RE = re.compile(
    r"(\d+)\s+(passed|failed|skipped|error|errors|xfailed|xpassed|warnings?)"
)


class RepositoryError(RuntimeError):
    """Raised when a repository management operation fails."""


class RepositoryDirtyError(RepositoryError):
    """Raised when the base repository working tree is not clean."""


class RepositoryManager:
    """Manages the pristine base repository lifecycle for Phase 1 and downstream stages."""

    def __init__(self, config: AppConfig) -> None:
        """Initialize RepositoryManager with validated application configuration."""
        self.config = config
        self.repo_dir = config.repo_local_dir
        self.venv_dir = config.repo_venv_dir
        self._repo: Repo | None = None

    @property
    def repo(self) -> Repo:
        """Return the opened GitPython Repo instance, opening it if needed."""
        if self._repo is None:
            if not self.repo_dir.exists():
                raise RepositoryError(
                    f"Repository directory does not exist: {self.repo_dir}. Run clone first."
                )
            try:
                self._repo = Repo(self.repo_dir)
            except InvalidGitRepositoryError as exc:
                raise RepositoryError(
                    f"Directory exists but is not a valid Git repository: {self.repo_dir}"
                ) from exc
        return self._repo

    def clone_or_open(self) -> Repo:
        """Clone the configured repository if absent, or open and validate existing clone."""
        if self.repo_dir.exists() and (self.repo_dir / ".git").exists():
            repo = self.repo
            origin_urls = list(repo.remotes.origin.urls) if "origin" in repo.remotes else []
            expected_url = self.config.repository.url.rstrip("/")
            normalized_urls = [url.rstrip("/") for url in origin_urls]
            if expected_url not in normalized_urls and f"{expected_url}.git" not in normalized_urls:
                raise RepositoryError(
                    f"Existing repository at {self.repo_dir} has origin {origin_urls}, "
                    f"expected {self.config.repository.url}"
                )
            logger.info("Opened existing repository at %s", self.repo_dir)
            return repo

        if self.repo_dir.exists() and any(self.repo_dir.iterdir()):
            raise RepositoryError(
                f"Target repository path {self.repo_dir} exists and is not a git clone."
            )

        self.repo_dir.parent.mkdir(parents=True, exist_ok=True)
        logger.info(
            "Cloning %s into %s",
            self.config.repository.url,
            self.repo_dir,
        )
        try:
            self._repo = Repo.clone_from(
                url=self.config.repository.url,
                to_path=str(self.repo_dir),
            )
        except GitCommandError as exc:
            raise RepositoryError(
                f"Failed to clone {self.config.repository.url}: {exc}"
            ) from exc
        return self._repo

    def list_stable_tags(self, limit: int = 15) -> list[dict[str, str]]:
        """Return recent non-prerelease tags sorted by tagger/committer date descending."""
        repo = self.repo
        stable_tags: list[tuple[int, str, str]] = []
        prerelease_re = re.compile(r"(alpha|beta|rc|dev|a\d+|b\d+)", re.IGNORECASE)
        for tag in repo.tags:
            if prerelease_re.search(tag.name):
                continue
            commit = tag.commit
            stable_tags.append((commit.committed_date, tag.name, commit.hexsha))

        stable_tags.sort(key=lambda item: item[0], reverse=True)
        return [
            {"tag": name, "sha": sha}
            for _, name, sha in stable_tags[:limit]
        ]

    def checkout_commit(self, target_ref: str | None = None) -> CommitInfo:
        """Resolve and checkout the target commit/tag cleanly in detached HEAD state."""
        repo = self.repo
        ref = (
            target_ref
            or self.config.repository.base_commit_sha
            or self.config.repository.target_ref
        )
        if not ref:
            raise RepositoryError(
                "No target_ref or base_commit_sha provided for checkout."
            )

        self.verify_clean_working_tree(context="before checkout")

        try:
            commit = repo.commit(ref)
        except Exception as exc:
            raise RepositoryError(
                f"Could not resolve git reference '{ref}' in {self.repo_dir}: {exc}"
            ) from exc

        full_sha = commit.hexsha.lower()
        try:
            repo.git.checkout("--detach", full_sha)
        except GitCommandError as exc:
            raise RepositoryError(
                f"Failed to checkout commit {full_sha}: {exc}"
            ) from exc

        head_sha = repo.head.commit.hexsha.lower()
        if head_sha != full_sha:
            raise RepositoryError(
                f"HEAD mismatch after checkout: expected {full_sha}, got {head_sha}"
            )

        matching_tags = [tag.name for tag in repo.tags if tag.commit.hexsha.lower() == full_sha]
        info = CommitInfo(
            sha=full_sha,
            short_sha=full_sha[:10],
            author_name=commit.author.name or "",
            author_email=commit.author.email or "",
            authored_date=commit.authored_datetime.isoformat(),
            message_summary=commit.summary.strip(),
            ref_requested=ref,
            matching_tags=sorted(matching_tags),
        )
        logger.info("Checked out %s (%s)", info.sha, ", ".join(matching_tags) or ref)
        return info

    def get_clean_status(self) -> RepoCleanStatus:
        """Inspect Git working tree status using git status --porcelain."""
        repo = self.repo
        porcelain_output = repo.git.status("--porcelain")
        porcelain_lines = [line for line in porcelain_output.splitlines() if line.strip()]

        modified_files: list[str] = []
        staged_files: list[str] = []
        untracked_files: list[str] = []

        for line in porcelain_lines:
            status_code = line[:2]
            file_path = line[3:]
            if status_code == "??":
                untracked_files.append(file_path)
            else:
                if status_code[0] not in (" ", "?"):
                    staged_files.append(file_path)
                if status_code[1] not in (" ", "?"):
                    modified_files.append(file_path)

        is_clean = len(porcelain_lines) == 0 and not repo.is_dirty(untracked_files=True)
        return RepoCleanStatus(
            is_clean=is_clean,
            head_detached=repo.head.is_detached,
            modified_files=modified_files,
            staged_files=staged_files,
            untracked_files=untracked_files,
            porcelain_lines=porcelain_lines,
        )

    def verify_clean_working_tree(self, context: str = "verification") -> RepoCleanStatus:
        """Verify that the Git working tree is clean, raising RepositoryDirtyError otherwise."""
        status = self.get_clean_status()
        if not status.is_clean:
            raise RepositoryDirtyError(
                f"Repository working tree at {self.repo_dir} is not clean ({context}). "
                f"Porcelain entries: {status.porcelain_lines}"
            )
        logger.info("Verified clean working tree (%s)", context)
        return status

    def _venv_python(self) -> Path:
        """Return the Python executable inside the target repository's isolated venv."""
        if sys.platform == "win32":
            return self.venv_dir / "Scripts" / "python.exe"
        return self.venv_dir / "bin" / "python"

    def ensure_isolated_venv(self) -> Path:
        """Create an isolated virtualenv outside the repo working tree if not present."""
        python_bin = self._venv_python()
        if not python_bin.exists():
            self.venv_dir.parent.mkdir(parents=True, exist_ok=True)
            logger.info("Creating isolated virtualenv at %s", self.venv_dir)
            result = subprocess.run(
                [sys.executable, "-m", "venv", str(self.venv_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode != 0:
                raise RepositoryError(
                    f"Failed to create virtualenv at {self.venv_dir}: {result.stderr}"
                )
        return python_bin

    def _discover_test_dependencies(self) -> list[str]:
        """Inspect pyproject.toml and requirements/ to discover test dependencies."""
        deps: list[str] = []
        pyproject_path = self.repo_dir / "pyproject.toml"
        if pyproject_path.exists():
            with pyproject_path.open("rb") as fh:
                pyproject_data = tomllib.load(fh)

            dependency_groups = pyproject_data.get("dependency-groups", {})
            for group_name in ("tests", "test", "dev"):
                group_items = dependency_groups.get(group_name, [])
                if isinstance(group_items, list):
                    for item in group_items:
                        if isinstance(item, str):
                            deps.append(item)

            optional_deps = pyproject_data.get("project", {}).get("optional-dependencies", {})
            for group_name in ("tests", "test", "dev"):
                group_items = optional_deps.get(group_name, [])
                if isinstance(group_items, list):
                    for item in group_items:
                        if isinstance(item, str):
                            deps.append(item)

        return deps

    def install_dependencies(self) -> DependencyInstallResult:
        """Install the target repository and its test dependencies into the isolated venv."""
        start_time = time.monotonic()
        python_bin = self.ensure_isolated_venv()

        commands_to_run: list[list[str]] = []
        requirements_tests = self.repo_dir / "requirements" / "tests.txt"
        if requirements_tests.exists():
            commands_to_run.append(
                [str(python_bin), "-m", "pip", "install", "-r", str(requirements_tests)]
            )

        discovered_deps = self._discover_test_dependencies()
        if discovered_deps:
            commands_to_run.append(
                [str(python_bin), "-m", "pip", "install", *discovered_deps]
            )
        elif not requirements_tests.exists():
            commands_to_run.append(
                [str(python_bin), "-m", "pip", "install", "pytest"]
            )

        # Install the target package without modifying its git working tree.
        commands_to_run.append(
            [str(python_bin), "-m", "pip", "install", "--no-build-isolation", str(self.repo_dir)]
        )

        # Ensure pip / setuptools / wheel exist or fall back cleanly if --no-build-isolation fails
        # because build backend (e.g. flit_core) isn't pre-installed in fresh venv.
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"

        executed_commands: list[list[str]] = []
        for idx, cmd in enumerate(commands_to_run):
            logger.info("Running dependency install command: %s", " ".join(cmd))
            proc = subprocess.run(
                cmd,
                cwd=str(self.repo_dir),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            executed_commands.append(cmd)
            if proc.returncode != 0 and idx == len(commands_to_run) - 1 and "--no-build-isolation" in cmd:
                # Retry with standard PEP 517 build isolation when backend isn't cached locally.
                fallback_cmd = [part for part in cmd if part != "--no-build-isolation"]
                logger.info("Retrying package install with build isolation: %s", " ".join(fallback_cmd))
                proc = subprocess.run(
                    fallback_cmd,
                    cwd=str(self.repo_dir),
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                executed_commands[-1] = fallback_cmd

            if proc.returncode != 0:
                raise RepositoryError(
                    f"Dependency installation command failed ({' '.join(cmd)}):\n"
                    f"STDOUT:\n{proc.stdout[-2000:]}\nSTDERR:\n{proc.stderr[-2000:]}"
                )

        py_ver_proc = subprocess.run(
            [str(python_bin), "--version"],
            capture_output=True,
            text=True,
            check=True,
        )
        freeze_proc = subprocess.run(
            [str(python_bin), "-m", "pip", "freeze"],
            capture_output=True,
            text=True,
            check=True,
        )
        packages = [line.strip() for line in freeze_proc.stdout.splitlines() if line.strip()]
        duration = round(time.monotonic() - start_time, 3)

        # Verify that installing dependencies left the base repository clean.
        self.verify_clean_working_tree(context="after dependency install")

        return DependencyInstallResult(
            venv_path=str(self.venv_dir),
            python_executable=str(python_bin),
            python_version=py_ver_proc.stdout.strip(),
            install_commands=executed_commands,
            installed_packages_count=len(packages),
            installed_packages=packages,
            succeeded=True,
            duration_seconds=duration,
        )

    @staticmethod
    def _parse_pytest_summary(output: str) -> dict[str, int | str]:
        """Extract structured test counts from pytest's summary output."""
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        summary_line = ""
        for line in reversed(lines):
            if _SUMMARY_COUNT_RE.search(line) and (
                "passed" in line or "failed" in line or "error" in line or "skipped" in line
            ):
                summary_line = line
                break

        counts = {
            "passed": 0,
            "failed": 0,
            "skipped": 0,
            "errors": 0,
            "xfailed": 0,
            "xpassed": 0,
        }
        if summary_line:
            for count_str, label in _SUMMARY_COUNT_RE.findall(summary_line):
                val = int(count_str)
                if label == "passed":
                    counts["passed"] = val
                elif label == "failed":
                    counts["failed"] = val
                elif label == "skipped":
                    counts["skipped"] = val
                elif label in ("error", "errors"):
                    counts["errors"] = val
                elif label == "xfailed":
                    counts["xfailed"] = val
                elif label == "xpassed":
                    counts["xpassed"] = val

        total_reported = (
            counts["passed"]
            + counts["failed"]
            + counts["skipped"]
            + counts["errors"]
            + counts["xfailed"]
            + counts["xpassed"]
        )
        return {
            **counts,
            "total_reported": total_reported,
            "summary_line": summary_line,
        }

    def run_test_suite(
        self,
        work_dir: Path | None = None,
        extra_args: Iterable[str] | None = None,
    ) -> TestRunResult:
        """Execute the repository test suite inside the isolated virtualenv."""
        target_dir = work_dir or self.repo_dir
        python_bin = self._venv_python()
        if not python_bin.exists():
            raise RepositoryError(
                f"Isolated virtualenv python not found at {python_bin}. Install dependencies first."
            )

        args = list(self.config.repository.test_args)
        if extra_args:
            args.extend(extra_args)

        cmd = [str(python_bin), "-m", self.config.repository.test_runner, *args]
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"

        logger.info("Executing test suite in %s: %s", target_dir, " ".join(cmd))
        start_time = time.monotonic()
        proc = subprocess.run(
            cmd,
            cwd=str(target_dir),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        duration = round(time.monotonic() - start_time, 3)

        combined_output = f"{proc.stdout}\n{proc.stderr}"
        parsed = self._parse_pytest_summary(combined_output)

        return TestRunResult(
            command=cmd,
            working_directory=str(target_dir),
            exit_code=proc.returncode,
            passed_overall=(proc.returncode == 0),
            passed=int(parsed["passed"]),
            failed=int(parsed["failed"]),
            skipped=int(parsed["skipped"]),
            errors=int(parsed["errors"]),
            xfailed=int(parsed["xfailed"]),
            xpassed=int(parsed["xpassed"]),
            total_reported=int(parsed["total_reported"]),
            duration_seconds=duration,
            summary_line=str(parsed["summary_line"]),
            stdout_tail=proc.stdout[-3000:],
            stderr_tail=proc.stderr[-3000:],
        )

    def save_reports(self, metadata: RepositoryMetadata) -> dict[str, Path]:
        """Persist repository metadata, test results, and a Markdown summary under reports/."""
        reports_dir = self.config.reports_dir
        reports_dir.mkdir(parents=True, exist_ok=True)

        metadata_path = reports_dir / "repository_metadata.json"
        test_results_path = reports_dir / "base_test_results.json"
        markdown_path = reports_dir / "phase1_repository_report.md"

        metadata_path.write_text(
            json.dumps(metadata.model_dump(), indent=2) + "\n",
            encoding="utf-8",
        )
        test_results_path.write_text(
            json.dumps(metadata.initial_test_run.model_dump(), indent=2) + "\n",
            encoding="utf-8",
        )

        tags_str = ", ".join(metadata.base_commit.matching_tags) or "none"
        md_lines = [
            "# Phase 1: Base Repository Verification Report",
            "",
            f"- **Repository**: `{metadata.repo_name}` ({metadata.repo_url})",
            f"- **Local Clone Path**: `{metadata.local_path}`",
            f"- **Isolated Venv Path**: `{metadata.venv_path}`",
            f"- **Python Runtime**: `{metadata.dependency_install.python_version}`",
            f"- **Base Commit SHA (40-char)**: `{metadata.base_commit.sha}`",
            f"- **Requested Ref**: `{metadata.base_commit.ref_requested}`",
            f"- **Matching Tags**: `{tags_str}`",
            f"- **Commit Summary**: {metadata.base_commit.message_summary}",
            f"- **Clean After Checkout**: `{metadata.clean_status_after_checkout.is_clean}`",
            f"- **Clean After Install**: `{metadata.clean_status_after_install.is_clean}`",
            f"- **Clean After Tests**: `{metadata.clean_status_after_tests.is_clean}`",
            "",
            "## Initial Test Suite Execution",
            "",
            f"- **Command**: `{' '.join(metadata.initial_test_run.command)}`",
            f"- **Exit Code**: `{metadata.initial_test_run.exit_code}`",
            f"- **Passed Overall**: `{metadata.initial_test_run.passed_overall}`",
            f"- **Summary**: `{metadata.initial_test_run.summary_line}`",
            f"- **Counts**: passed={metadata.initial_test_run.passed}, "
            f"failed={metadata.initial_test_run.failed}, "
            f"skipped={metadata.initial_test_run.skipped}, "
            f"errors={metadata.initial_test_run.errors}, "
            f"xfailed={metadata.initial_test_run.xfailed}, "
            f"xpassed={metadata.initial_test_run.xpassed}",
            f"- **Duration**: `{metadata.initial_test_run.duration_seconds}s`",
            "",
            "## Installed Packages",
            "",
            f"Total packages in isolated environment: {metadata.dependency_install.installed_packages_count}",
            "",
        ]
        markdown_path.write_text("\n".join(md_lines), encoding="utf-8")

        return {
            "metadata": metadata_path,
            "test_results": test_results_path,
            "markdown_report": markdown_path,
        }

    def setup_base_repository(self, target_ref: str | None = None) -> tuple[RepositoryMetadata, dict[str, Path]]:
        """Execute the complete Phase 1 base repository setup and verification workflow."""
        self.clone_or_open()
        commit_info = self.checkout_commit(target_ref=target_ref)
        clean_after_checkout = self.verify_clean_working_tree(context="after checkout")

        dep_result = self.install_dependencies()
        clean_after_install = self.verify_clean_working_tree(context="after dependency install")

        test_result = self.run_test_suite()
        clean_after_tests = self.verify_clean_working_tree(context="after base test suite")

        if not test_result.passed_overall:
            raise RepositoryError(
                f"Base repository test suite failed at commit {commit_info.sha} "
                f"(exit code {test_result.exit_code}): {test_result.summary_line}\n"
                f"{test_result.stdout_tail}"
            )

        metadata = RepositoryMetadata(
            repo_name=self.config.repository.name,
            repo_url=self.config.repository.url,
            local_path=str(self.repo_dir),
            venv_path=str(self.venv_dir),
            language=self.config.repository.language,
            test_runner=self.config.repository.test_runner,
            base_commit=commit_info,
            clean_status_after_checkout=clean_after_checkout,
            dependency_install=dep_result,
            clean_status_after_install=clean_after_install,
            initial_test_run=test_result,
            clean_status_after_tests=clean_after_tests,
        )
        report_paths = self.save_reports(metadata)
        logger.info("Saved Phase 1 reports: %s", {k: str(v) for k, v in report_paths.items()})
        return metadata, report_paths
