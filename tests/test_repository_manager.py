"""Unit and integration tests for Module A: RepositoryManager."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner
from git import Repo

from config.settings import load_config
from main import cli
from pipeline.repository_manager import (
    RepositoryDirtyError,
    RepositoryError,
    RepositoryManager,
)


def _create_sample_upstream_repo(base_dir: Path) -> tuple[Path, str]:
    """Create a local bare Git repository with two commits and a stable tag."""
    work_dir = base_dir / "upstream_work"
    bare_dir = base_dir / "upstream_bare.git"
    work_dir.mkdir(parents=True, exist_ok=True)

    repo = Repo.init(work_dir)
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "Test Author")
        cw.set_value("user", "email", "test@example.com")

    (work_dir / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["setuptools"]\nbuild-backend = "setuptools.build_meta"\n\n'
        '[project]\nname = "samplepkg"\nversion = "0.1.0"\n',
        encoding="utf-8",
    )
    pkg_dir = work_dir / "samplepkg"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    tests_dir = work_dir / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_sample.py").write_text(
        "from samplepkg import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )

    repo.index.add(["pyproject.toml", "samplepkg/__init__.py", "tests/test_sample.py"])
    first_commit = repo.index.commit("Initial release")
    repo.create_tag("1.0.0", ref=first_commit)

    (pkg_dir / "__init__.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n\ndef mul(a: int, b: int) -> int:\n    return a * b\n",
        encoding="utf-8",
    )
    repo.index.add(["samplepkg/__init__.py"])
    repo.index.commit("Add mul helper")

    Repo.clone_from(str(work_dir), str(bare_dir), bare=True)
    return bare_dir, first_commit.hexsha.lower()


def _write_test_config(tmp_path: Path, repo_url: str, target_ref: str) -> Path:
    """Write an isolated config.yaml pointing to a local test repository."""
    cfg_data = {
        "project": {"name": "TaskForge AI", "version": "0.1.0", "phase": 1},
        "repository": {
            "name": "pallets/click",
            "url": repo_url,
            "local_path": str(tmp_path / "workspace" / "repositories" / "click"),
            "venv_path": str(tmp_path / "workspace" / "envs" / "click"),
            "target_ref": target_ref,
            "base_commit_sha": None,
            "language": "python",
            "test_runner": "pytest",
            "test_args": ["-q", "-p", "no:cacheprovider"],
        },
        "paths": {
            "workspace": str(tmp_path / "workspace"),
            "generated_tasks": str(tmp_path / "generated_tasks"),
            "reports": str(tmp_path / "reports"),
            "logs": str(tmp_path / "logs"),
            "prompts": str(tmp_path / "prompts"),
        },
    }
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg_data), encoding="utf-8")
    return cfg_path


def test_parse_pytest_summary() -> None:
    """Pytest summary parser extracts counts accurately."""
    sample = "....\n42 passed, 2 skipped, 1 xfailed in 1.23s\n"
    parsed = RepositoryManager._parse_pytest_summary(sample)
    assert parsed["passed"] == 42
    assert parsed["skipped"] == 2
    assert parsed["xfailed"] == 1
    assert parsed["failed"] == 0
    assert parsed["total_reported"] == 45


def test_clone_checkout_clean_and_dirty_detection(tmp_path: Path) -> None:
    """RepositoryManager clones, checks out 40-char SHA, and rejects dirty trees."""
    bare_dir, tagged_sha = _create_sample_upstream_repo(tmp_path)
    cfg_path = _write_test_config(tmp_path, str(bare_dir), "1.0.0")
    cfg = load_config(config_path=cfg_path)
    manager = RepositoryManager(cfg)

    manager.clone_or_open()
    commit_info = manager.checkout_commit()
    assert commit_info.sha == tagged_sha
    assert len(commit_info.sha) == 40
    assert commit_info.matching_tags == ["1.0.0"]

    clean_status = manager.verify_clean_working_tree()
    assert clean_status.is_clean is True
    assert clean_status.head_detached is True

    # Dirty the working tree with an untracked file and verify detection.
    (manager.repo_dir / "untracked_scratch.txt").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(RepositoryDirtyError, match="not clean"):
        manager.verify_clean_working_tree(context="dirty check")


def test_wrong_origin_raises_repository_error(tmp_path: Path) -> None:
    """Opening an existing clone with a mismatched origin URL raises RepositoryError."""
    bare_dir, _ = _create_sample_upstream_repo(tmp_path)
    cfg_path = _write_test_config(tmp_path, str(bare_dir), "1.0.0")
    cfg = load_config(config_path=cfg_path)
    manager = RepositoryManager(cfg)
    manager.clone_or_open()

    mismatch_cfg_path = _write_test_config(
        tmp_path, "https://github.com/pallets/click.git", "1.0.0"
    )
    mismatch_cfg = load_config(config_path=mismatch_cfg_path)
    mismatch_manager = RepositoryManager(mismatch_cfg)
    with pytest.raises(RepositoryError, match="origin"):
        mismatch_manager.clone_or_open()


def test_cli_repo_status_and_tags_on_local_repo(tmp_path: Path) -> None:
    """CLI commands repo-tags and repo-status output valid JSON for a cloned repo."""
    bare_dir, tagged_sha = _create_sample_upstream_repo(tmp_path)
    cfg_path = _write_test_config(tmp_path, str(bare_dir), "1.0.0")
    cfg = load_config(config_path=cfg_path)
    manager = RepositoryManager(cfg)
    manager.clone_or_open()
    manager.checkout_commit()

    runner = CliRunner()
    tags_res = runner.invoke(cli, ["--config", str(cfg_path), "repo-tags"])
    assert tags_res.exit_code == 0, tags_res.output
    tags_data = json.loads(tags_res.stdout)
    assert tags_data[0]["tag"] == "1.0.0"
    assert tags_data[0]["sha"] == tagged_sha

    status_res = runner.invoke(cli, ["--config", str(cfg_path), "repo-status"])
    assert status_res.exit_code == 0, status_res.output
    status_data = json.loads(status_res.stdout)
    assert status_data["head_sha"] == tagged_sha
    assert status_data["clean_status"]["is_clean"] is True
