# TaskForge AI

Automated Coding Task Factory built for the **Innodata AI Hackathon – Track 1: Coding Task Factory**.

TaskForge AI takes an approved public GitHub repository at a verified base commit, analyzes its architecture, generates and filters diverse feature-development tasks, produces reference implementations and independent tests, packages them into Harbor-compatible Docker tasks, and validates them with Harbor `0.25.x` (`nop` and `oracle` runs).

## Current Status

- **Phase 1: Environment setup and repository manager** — **Complete**
- **Phase 2: Repository analysis engine** — **Complete**
- **Target Repository**: `pallets/click` (`https://github.com/pallets/click.git`)
- **Verified Base Tag / Commit SHA**: `8.5.1` (`cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`)
- **Base Test Suite**: `2433 passed, 25 skipped, 31000 deselected, 1 xfailed in 3.28s` (exit code `0`)
- **AST Analysis Summary**: `17` source modules, `59` public classes, `65` public functions, `59` test files (`575` AST test functions), `21` identified extension points

## Project Structure

```text
taskforge-ai/
├── main.py                        # CLI entry point (Click)
├── config.yaml                    # Pipeline and repository configuration
├── requirements.txt               # TaskForge AI Python dependencies
├── .env.example                   # Environment variable template for AI providers
├── .gitignore
├── README.md
├── DEVELOPMENT_PROGRESS.md        # Phase-by-phase engineering log
├── config/
│   ├── __init__.py
│   └── settings.py                # Pydantic-validated config & logging setup
├── models/
│   ├── __init__.py
│   ├── analysis.py                # Pydantic models for AST & extension-point analysis
│   └── repository.py              # Pydantic models for commits, clean status, and test runs
├── pipeline/
│   ├── __init__.py
│   ├── repository_analyzer.py     # Module B: Static & Python AST repository analyzer
│   └── repository_manager.py      # Module A: Base repository lifecycle manager
├── prompts/                       # Prompt templates (Phases 3+)
├── workspace/                     # Cloned target repo & isolated target venv
├── generated_tasks/               # Harbor task packages (Phases 5+)
├── reports/                       # Generated JSON & Markdown verification reports
├── logs/                          # Structured execution logs
└── tests/                         # Factory unit & integration tests
    ├── test_config.py
    ├── test_repository_analyzer.py
    └── test_repository_manager.py
```

## Environment Setup

1. Create and activate a Python 3 virtual environment:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

   > **macOS iCloud Desktop Note:** If this project resides inside an iCloud-synced `Desktop` folder with *Optimize Mac Storage* enabled, macOS can mark virtualenv and cloned git files as `dataless`, causing severe Python/Git stalls. Keeping `.venv` and `workspace` backed by `.nosync` directories (symlinked at `.venv -> .venv.nosync` and `workspace -> workspace.nosync`) prevents iCloud eviction while preserving standard project paths.

2. Configure environment variables before AI phases (Phase 3+):

   ```bash
   cp .env.example .env
   ```

   Populate only the API key(s) and model settings for your chosen provider. Never commit `.env`.

3. Prerequisite tools for later phases:
   - **Docker** and **Harbor `0.25.x`** are required starting in **Phase 7** (neither is currently installed in `PATH` on this machine).

## Phase 1 & Phase 2 CLI Usage

Run the Phase 1 base repository setup and verification pipeline:

```bash
.venv/bin/python main.py repo-setup
```

Run Phase 2 static & AST repository analysis:

```bash
.venv/bin/python main.py repo-analyze
```

Other Phase 1 commands:

```bash
# List recent stable release tags and 40-char SHAs
.venv/bin/python main.py repo-tags --limit 10

# Inspect current base repository HEAD SHA and working tree cleanliness
.venv/bin/python main.py repo-status

# Re-run the base repository test suite without modifying the working tree
.venv/bin/python main.py repo-test
```

## Running Factory Tests

```bash
.venv/bin/python -m pytest tests/ -v
```

## Generated Phase 1 & Phase 2 Artifacts

### Phase 2 Analysis Artifacts (`workspace/analysis/`)
- [`workspace/analysis/file_structure.json`](workspace/analysis/file_structure.json) — Categorized directory and file structure (excluding `.git`, caches, and virtualenvs) plus any parse errors.
- [`workspace/analysis/api_inventory.json`](workspace/analysis/api_inventory.json) — Public API surface, AST-extracted modules, classes, methods, functions, signatures, and identified extension points.
- [`workspace/analysis/dependency_report.json`](workspace/analysis/dependency_report.json) — `pyproject.toml` dependency metadata, stdlib/third-party import detection, and internal module import graph.
- [`workspace/analysis/test_inventory.json`](workspace/analysis/test_inventory.json) — Existing test files, `test_*` functions, `Test*` classes, fixtures, markers, and source-module-to-test mapping.
- [`workspace/analysis/architecture_summary.md`](workspace/analysis/architecture_summary.md) — Human-readable repository architecture and extension-point summary.

### Reports & Logs (`reports/` & `logs/`)
- [`reports/repository_metadata.json`](reports/repository_metadata.json) — Full 40-char SHA, commit metadata, clean-tree checks, isolated dependency freeze, and test run snapshot.
- [`reports/base_test_results.json`](reports/base_test_results.json) — Structured base test suite results.
- [`reports/phase1_repository_report.md`](reports/phase1_repository_report.md) — Human-readable Phase 1 verification summary.
- [`reports/repository_analysis.json`](reports/repository_analysis.json) — Combined Phase 2 AST, public API, dependency, test-mapping, and extension-point dataset.
- [`reports/repository_architecture_report.md`](reports/repository_architecture_report.md) — Copy of the repository architecture report.
- [`logs/taskforge.log`](logs/taskforge.log) — Execution log.
