"""Unit tests for TaskForge AI configuration loading and validation."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from config.settings import ALLOWED_REPOSITORIES, load_config


def test_load_default_config() -> None:
    """Default config.yaml loads and validates without errors."""
    cfg = load_config()
    assert cfg.project.name == "TaskForge AI"
    assert cfg.repository.name == "pallets/click"
    assert cfg.repository.name in ALLOWED_REPOSITORIES
    assert cfg.repo_local_dir.name == "click"


def test_reject_disallowed_repository(tmp_path: Path) -> None:
    """Configuration rejects repositories outside the three competition-approved repos."""
    bad_cfg = {
        "repository": {
            "name": "psf/requests",
            "url": "https://github.com/psf/requests.git",
            "local_path": "workspace/repositories/requests",
            "venv_path": "workspace/envs/requests",
        }
    }
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(yaml.safe_dump(bad_cfg), encoding="utf-8")

    with pytest.raises(ValueError, match="not permitted"):
        load_config(config_path=cfg_path)


def test_reject_invalid_base_commit_sha(tmp_path: Path) -> None:
    """Configuration rejects non-40-character base_commit_sha values."""
    bad_cfg = {
        "repository": {
            "name": "pallets/click",
            "url": "https://github.com/pallets/click.git",
            "local_path": "workspace/repositories/click",
            "venv_path": "workspace/envs/click",
            "base_commit_sha": "abc123",
        }
    }
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(yaml.safe_dump(bad_cfg), encoding="utf-8")

    with pytest.raises(ValueError, match="40-character"):
        load_config(config_path=cfg_path)
