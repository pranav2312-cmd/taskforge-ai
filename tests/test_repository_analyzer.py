"""Unit and integration tests for Module B: RepositoryAnalyzer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner
from git import Repo

from config.settings import load_config
from main import cli
from pipeline.repository_analyzer import RepositoryAnalysisError, RepositoryAnalyzer
from pipeline.repository_manager import RepositoryDirtyError


def _create_sample_python_repo(tmp_path: Path) -> tuple[Path, str]:
    """Create a realistic src-layout Python git repository for analyzer testing."""
    repo_dir = tmp_path / "sample_repo"
    (repo_dir / "src" / "mycli").mkdir(parents=True)
    (repo_dir / "tests").mkdir(parents=True)
    (repo_dir / "docs").mkdir(parents=True)

    (repo_dir / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["flit_core>=3.11,<4"]\nbuild-backend = "flit_core.buildapi"\n\n'
        '[project]\nname = "mycli"\nversion = "1.0.0"\nrequires-python = ">=3.11"\n'
        'dependencies = ["rich>=13.0"]\n\n'
        '[dependency-groups]\ntests = ["pytest"]\n\n'
        '[tool.pytest.ini_options]\ntestpaths = ["tests"]\naddopts = "-m \'not stress\'"\n'
        'markers = ["stress: slow tests"]\n',
        encoding="utf-8",
    )
    (repo_dir / "README.md").write_text("# MyCLI\n", encoding="utf-8")
    (repo_dir / "docs" / "guide.md").write_text("# Guide\n", encoding="utf-8")

    (repo_dir / "src" / "mycli" / "__init__.py").write_text(
        '"""Top-level package."""\n\n'
        "from .core import Command as Command\n"
        "from .core import run_command as run_command\n\n"
        "def __getattr__(name: str) -> object:\n"
        '    if name == "LegacyCommand":\n'
        "        return Command\n"
        "    raise AttributeError(name)\n",
        encoding="utf-8",
    )

    (repo_dir / "src" / "mycli" / "core.py").write_text(
        '"""Core command abstractions."""\n\n'
        "from __future__ import annotations\n"
        "import os\n"
        "import typing as t\n"
        "import rich\n\n"
        "DEFAULT_EXIT_CODE = 0\n\n"
        "class BasePlugin:\n"
        '    """Base plugin extension point."""\n\n'
        "    def execute(self, payload: str, verbose: bool = False) -> int:\n"
        '        """Run plugin."""\n'
        "        raise NotImplementedError\n\n"
        "class Command(BasePlugin):\n"
        '    """Executable command."""\n'
        "    context_class = dict\n\n"
        "    def execute(self, payload: str, verbose: bool = False) -> int:\n"
        "        return 0\n\n"
        "@t.overload\n"
        "def run_command(cmd: Command) -> int: ...\n\n"
        "def run_command(cmd: Command, *args: str, **kwargs: object) -> int:\n"
        '    """Invoke a command."""\n'
        "    return cmd.execute(' '.join(args))\n\n"
        "def _internal_helper() -> None:\n"
        "    pass\n",
        encoding="utf-8",
    )

    (repo_dir / "tests" / "test_core.py").write_text(
        "import pytest\n"
        "import mycli\n"
        "from mycli.core import Command, run_command\n\n"
        "@pytest.fixture\n"
        "def sample_cmd():\n"
        "    return Command()\n\n"
        "@pytest.mark.stress\n"
        "def test_run_command(sample_cmd):\n"
        "    assert run_command(sample_cmd, 'a') == 0\n\n"
        "class TestPlugin:\n"
        "    def test_execute(self):\n"
        "        assert Command().execute('x') == 0\n",
        encoding="utf-8",
    )

    repo = Repo.init(repo_dir)
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "Analyzer Test")
        cw.set_value("user", "email", "analyzer@example.com")
    repo.index.add(
        [
            "pyproject.toml",
            "README.md",
            "docs/guide.md",
            "src/mycli/__init__.py",
            "src/mycli/core.py",
            "tests/test_core.py",
        ]
    )
    commit = repo.index.commit("Initial sample repo")
    return repo_dir, commit.hexsha.lower()


def _write_analyzer_config(tmp_path: Path, repo_dir: Path) -> Path:
    cfg_data = {
        "project": {"name": "TaskForge AI", "version": "0.1.0", "phase": 2},
        "repository": {
            "name": "pallets/click",
            "url": "https://github.com/pallets/click.git",
            "local_path": str(repo_dir),
            "venv_path": str(tmp_path / "venv"),
            "language": "python",
            "test_runner": "pytest",
        },
        "paths": {
            "workspace": str(tmp_path / "workspace"),
            "analysis": str(tmp_path / "workspace" / "analysis"),
            "generated_tasks": str(tmp_path / "generated_tasks"),
            "reports": str(tmp_path / "reports"),
            "logs": str(tmp_path / "logs"),
            "prompts": str(tmp_path / "prompts"),
        },
    }
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg_data), encoding="utf-8")
    return cfg_path


def test_repository_analyzer_extracts_ast_apis_tests_and_extensions(tmp_path: Path) -> None:
    """RepositoryAnalyzer extracts directory structure, AST symbols, deps, tests, and hooks."""
    repo_dir, commit_sha = _create_sample_python_repo(tmp_path)
    cfg_path = _write_analyzer_config(tmp_path, repo_dir)
    cfg = load_config(config_path=cfg_path)

    analyzer = RepositoryAnalyzer(cfg)
    report, report_paths = analyzer.analyze()

    assert report.base_commit_sha == commit_sha
    assert report.directory_summary.counts_by_category["source"] == 2
    assert report.directory_summary.counts_by_category["test"] == 1
    assert report.directory_summary.counts_by_category["docs"] == 2

    # Dependencies
    assert report.dependencies.requires_python == ">=3.11"
    assert report.dependencies.runtime_dependencies == ["rich>=13.0"]
    assert report.dependencies.dependency_groups == {"tests": ["pytest"]}
    assert "rich" in report.dependencies.third_party_imports_detected
    assert "os" in report.dependencies.stdlib_imports_detected

    # Public API
    assert report.public_api.package_name == "mycli"
    assert report.public_api.root_exports == ["Command", "run_command"]
    assert report.public_api.deprecated_dynamic_exports == ["LegacyCommand"]
    assert "mycli.core.Command" in report.public_api.public_classes
    assert "mycli.core.run_command" in report.public_api.public_functions
    assert "mycli.core._internal_helper" not in report.public_api.public_functions

    # Core module AST details
    core_mod = next(m for m in report.modules if m.module_name == "mycli.core")
    assert "DEFAULT_EXIT_CODE" in core_mod.module_constants
    assert [f.name for f in core_mod.functions if f.is_public] == ["run_command"]
    base_cls = next(c for c in core_mod.classes if c.name == "BasePlugin")
    exec_method = next(m for m in base_cls.methods if m.name == "execute")
    assert exec_method.raises_not_implemented is True
    assert "verbose: bool = False" in exec_method.signature

    # Tests & mapping
    assert report.test_suite.total_test_files == 1
    assert report.test_suite.total_test_functions == 2
    assert report.test_suite.total_test_classes == 1
    assert report.test_suite.total_fixtures == 1
    assert "tests/test_core.py" in report.test_suite.module_to_test_files["mycli.core"]
    assert "stress" in report.test_suite.test_files[0].markers_used

    # Extension points
    ep_titles = {ep.title for ep in report.extension_points}
    assert "Extensible class BasePlugin" in ep_titles
    assert "Extensible class Command" in ep_titles

    # Report & workspace/analysis files persisted
    for key in (
        "file_structure",
        "api_inventory",
        "dependency_report",
        "test_inventory",
        "architecture_summary",
        "json_report",
        "markdown_report",
    ):
        assert report_paths[key].exists(), f"Missing artifact: {key}"

    file_struct_data = json.loads(report_paths["file_structure"].read_text(encoding="utf-8"))
    assert file_struct_data["base_commit_sha"] == commit_sha
    assert ".git" not in file_struct_data["directory_summary"]["top_level_entries"]

    api_inv_data = json.loads(report_paths["api_inventory"].read_text(encoding="utf-8"))
    assert api_inv_data["public_api"]["package_name"] == "mycli"

    dep_data = json.loads(report_paths["dependency_report"].read_text(encoding="utf-8"))
    assert dep_data["dependencies"]["runtime_dependencies"] == ["rich>=13.0"]

    test_inv_data = json.loads(report_paths["test_inventory"].read_text(encoding="utf-8"))
    assert test_inv_data["test_suite"]["total_test_functions"] == 2


def test_repository_analyzer_excludes_caches_and_handles_syntax_errors(tmp_path: Path) -> None:
    """Analyzer excludes cache/venv directories and records syntax errors gracefully."""
    repo_dir, _ = _create_sample_python_repo(tmp_path)

    # Add cache/venv artifacts inside gitignored dirs or clean subdir + broken syntax file
    (repo_dir / "__pycache__").mkdir()
    (repo_dir / "__pycache__" / "ignored.pyc").write_bytes(b"\x00\x01")
    (repo_dir / ".venv").mkdir()
    (repo_dir / ".venv" / "ignored.py").write_text("x = 1\n", encoding="utf-8")
    (repo_dir / ".gitignore").write_text("__pycache__/\n.venv/\n", encoding="utf-8")
    (repo_dir / "src" / "mycli" / "broken.py").write_text("def oops(:\n", encoding="utf-8")

    repo = Repo(repo_dir)
    repo.index.add([".gitignore", "src/mycli/broken.py"])
    repo.index.commit("Add broken file and gitignore")

    cfg_path = _write_analyzer_config(tmp_path, repo_dir)
    cfg = load_config(config_path=cfg_path)
    report, report_paths = RepositoryAnalyzer(cfg).analyze()

    all_paths = report.directory_summary.source_files + report.directory_summary.other_files
    assert not any("__pycache__" in p or ".venv" in p for p in all_paths)
    assert len(report.parse_errors) == 1
    assert report.parse_errors[0]["file_path"] == "src/mycli/broken.py"
    assert "SyntaxError" in report.parse_errors[0]["error"]
    assert "Parse Errors" in report_paths["architecture_summary"].read_text(encoding="utf-8")


def test_repository_analyzer_rejects_dirty_and_missing_repo(tmp_path: Path) -> None:
    """RepositoryAnalyzer raises clear errors when repo is missing or dirty."""
    missing_dir = tmp_path / "does_not_exist"
    cfg_path = _write_analyzer_config(tmp_path, missing_dir)
    cfg = load_config(config_path=cfg_path)
    with pytest.raises(RepositoryAnalysisError, match="does not exist"):
        RepositoryAnalyzer(cfg).analyze()

    repo_dir, _ = _create_sample_python_repo(tmp_path)
    (repo_dir / "dirty.txt").write_text("untracked\n", encoding="utf-8")
    dirty_cfg_path = _write_analyzer_config(tmp_path, repo_dir)
    dirty_cfg = load_config(config_path=dirty_cfg_path)
    with pytest.raises(RepositoryDirtyError, match="not clean"):
        RepositoryAnalyzer(dirty_cfg).analyze()


def test_cli_repo_analyze_outputs_summary_json(tmp_path: Path) -> None:
    """CLI repo-analyze runs cleanly and prints structured JSON summary."""
    repo_dir, commit_sha = _create_sample_python_repo(tmp_path)
    cfg_path = _write_analyzer_config(tmp_path, repo_dir)

    runner = CliRunner()
    res = runner.invoke(cli, ["--config", str(cfg_path), "repo-analyze"])
    assert res.exit_code == 0, res.output
    data = json.loads(res.stdout)
    assert data["base_commit_sha"] == commit_sha
    assert data["source_modules"] == 2
    assert data["test_files"] == 1
    for key in (
        "file_structure",
        "api_inventory",
        "dependency_report",
        "test_inventory",
        "architecture_summary",
    ):
        assert Path(data["reports"][key]).exists()
