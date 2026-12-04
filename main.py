"""CLI entry point for TaskForge AI."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from config.settings import load_config, setup_logging
from pipeline.repository_analyzer import RepositoryAnalysisError, RepositoryAnalyzer
from pipeline.repository_manager import RepositoryError, RepositoryManager


@click.group()
@click.option(
    "--config",
    "config_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Path to configuration YAML file (defaults to config.yaml).",
)
@click.pass_context
def cli(ctx: click.Context, config_path: Path | None) -> None:
    """TaskForge AI - Automated Coding Task Factory CLI."""
    config = load_config(config_path=config_path)
    logger = setup_logging(config)
    ctx.ensure_object(dict)
    ctx.obj["config"] = config
    ctx.obj["logger"] = logger


@cli.command("repo-setup")
@click.option(
    "--ref",
    "target_ref",
    default=None,
    help="Optional git tag, branch, or 40-char SHA overriding config.yaml.",
)
@click.pass_context
def repo_setup(ctx: click.Context, target_ref: str | None) -> None:
    """Clone base repository, checkout stable commit, install deps, and run tests."""
    config = ctx.obj["config"]
    manager = RepositoryManager(config)
    try:
        metadata, report_paths = manager.setup_base_repository(target_ref=target_ref)
    except RepositoryError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    click.echo(f"Repository: {metadata.repo_name}")
    click.echo(f"Base Commit SHA: {metadata.base_commit.sha}")
    click.echo(f"Clean Working Tree: {metadata.clean_status_after_tests.is_clean}")
    click.echo(f"Test Summary: {metadata.initial_test_run.summary_line}")
    click.echo(f"Metadata Saved: {report_paths['metadata']}")


@cli.command("repo-tags")
@click.option("--limit", default=15, show_default=True, help="Number of recent stable tags to display.")
@click.pass_context
def repo_tags(ctx: click.Context, limit: int) -> None:
    """List recent stable release tags and commit SHAs in the cloned repository."""
    config = ctx.obj["config"]
    manager = RepositoryManager(config)
    try:
        manager.clone_or_open()
        tags = manager.list_stable_tags(limit=limit)
    except RepositoryError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    click.echo(json.dumps(tags, indent=2))


@cli.command("repo-status")
@click.pass_context
def repo_status(ctx: click.Context) -> None:
    """Inspect current base repository HEAD SHA and working tree cleanliness."""
    config = ctx.obj["config"]
    manager = RepositoryManager(config)
    try:
        head_sha = manager.repo.head.commit.hexsha.lower()
        clean_status = manager.get_clean_status()
    except RepositoryError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    payload = {
        "repo_name": config.repository.name,
        "local_path": str(manager.repo_dir),
        "head_sha": head_sha,
        "clean_status": clean_status.model_dump(),
    }
    click.echo(json.dumps(payload, indent=2))


@cli.command("repo-test")
@click.pass_context
def repo_test(ctx: click.Context) -> None:
    """Run the base repository test suite and verify the working tree stays clean."""
    config = ctx.obj["config"]
    manager = RepositoryManager(config)
    try:
        manager.verify_clean_working_tree(context="before test run")
        result = manager.run_test_suite()
        manager.verify_clean_working_tree(context="after test run")
    except RepositoryError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    click.echo(json.dumps(result.model_dump(), indent=2))
    if not result.passed_overall:
        sys.exit(result.exit_code or 1)


@cli.command("repo-analyze")
@click.pass_context
def repo_analyze(ctx: click.Context) -> None:
    """Analyze base repository structure, AST symbols, tests, and extension points."""
    config = ctx.obj["config"]
    analyzer = RepositoryAnalyzer(config)
    try:
        report, report_paths = analyzer.analyze()
    except (RepositoryAnalysisError, RepositoryError) as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    summary = {
        "repo_name": report.repo_name,
        "base_commit_sha": report.base_commit_sha,
        "source_modules": len(report.modules),
        "public_classes": len(report.public_api.public_classes),
        "public_functions": len(report.public_api.public_functions),
        "test_files": report.test_suite.total_test_files,
        "test_functions": report.test_suite.total_test_functions,
        "extension_points": len(report.extension_points),
        "reports": {k: str(v) for k, v in report_paths.items()},
    }
    click.echo(json.dumps(summary, indent=2))


if __name__ == "__main__":
    cli()
