# Repository Architecture Summary

- **Repository**: `pallets/click`
- **Base Commit SHA**: `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`
- **Analyzed At**: `2026-12-03T17:10:47.723670+00:00`
- **Requires Python**: `>=3.10`
- **Build Backend**: `flit_core.buildapi`
- **Runtime Third-Party Dependencies**: None (stdlib only)

## Directory Structure Summary

- **Total Files**: `169` across `23` subdirectories
- **Counts by Category**: `{'config': 5, 'docs': 45, 'examples': 39, 'other': 4, 'source': 17, 'test': 59}`
- **Top-Level Entries**: `.devcontainer, .editorconfig, .gitignore, .pre-commit-config.yaml, .readthedocs.yaml, CHANGES.md, LICENSE.txt, README.md, docs, examples, pyproject.toml, src, tests, uv.lock`

## Public API Surface

- **Primary Package**: `click`
- **Root Re-exports (64)**: `Abort, Argument, BOOL, BadArgumentUsage, BadOptionUsage, BadParameter, Choice, ClickException, Command, CommandCollection, Context, DateTime, FLOAT, File, FileError, FloatRange, Group, HelpFormatter, INT, IntRange, MissingParameter, NoSuchCommand, NoSuchOption, Option, ParamType, Parameter, ParameterSource, Path, STRING, Tuple` ...
- **Public Classes**: `59`
- **Public Module Functions**: `65`

## Source Modules Breakdown

| Module | File | LOC | Classes | Functions | Public Exports |
|---|---|---:|---:|---:|---:|
| `click` | `src/click/__init__.py` | 144 | 0 | 1 | 64 |
| `click._compat` | `src/click/_compat.py` | 590 | 3 | 27 | 15 |
| `click._termui_impl` | `src/click/_termui_impl.py` | 970 | 3 | 9 | 8 |
| `click._textwrap` | `src/click/_textwrap.py` | 188 | 1 | 1 | 1 |
| `click._utils` | `src/click/_utils.py` | 45 | 1 | 0 | 1 |
| `click._winconsole` | `src/click/_winconsole.py` | 292 | 4 | 5 | 9 |
| `click.core` | `src/click/core.py` | 3825 | 11 | 10 | 20 |
| `click.decorators` | `src/click/decorators.py` | 625 | 0 | 14 | 8 |
| `click.exceptions` | `src/click/exceptions.py` | 378 | 12 | 2 | 4 |
| `click.formatting` | `src/click/formatting.py` | 320 | 1 | 4 | 1 |
| `click.globals` | `src/click/globals.py` | 67 | 0 | 4 | 4 |
| `click.parser` | `src/click/parser.py` | 533 | 4 | 4 | 6 |
| `click.shell_completion` | `src/click/shell_completion.py` | 796 | 7 | 9 | 8 |
| `click.termui` | `src/click/termui.py` | 1024 | 0 | 20 | 9 |
| `click.testing` | `src/click/testing.py` | 796 | 7 | 2 | 3 |
| `click.types` | `src/click/types.py` | 1437 | 24 | 3 | 3 |
| `click.utils` | `src/click/utils.py` | 676 | 3 | 13 | 7 |

## Existing Test Suite Overview

- **Test Files**: `59`
- **Test Functions (`test_*`)**: `575`
- **Test Classes (`Test*`)**: `3`
- **Fixtures**: `11`
- **Pytest `addopts`**: `-m 'not stress'`

## Identified Extension Points

- **Extensible class TextWrapper** (`base_class_hook` — `src/click/_textwrap.py`)
  - Symbols: `TextWrapper`
  - Rationale: Subclassed by 1 class(es).
  - Mapped Test Files: 1
- **Extensible class Context** (`base_class_hook` — `src/click/core.py`)
  - Symbols: `Context`, `formatter_class`
  - Rationale: Exposes class factories (formatter_class).
  - Mapped Test Files: 10
- **Extensible class Command** (`base_class_hook` — `src/click/core.py`)
  - Symbols: `Command`, `context_class`
  - Rationale: Subclassed by 2 class(es); exposes class factories (context_class).
  - Mapped Test Files: 10
- **Extensible class Group** (`base_class_hook` — `src/click/core.py`)
  - Symbols: `Group`, `command_class`, `group_class`
  - Rationale: Subclassed by 2 class(es); exposes class factories (command_class, group_class).
  - Mapped Test Files: 10
- **Extensible class Parameter** (`base_class_hook` — `src/click/core.py`)
  - Symbols: `Parameter`
  - Rationale: Subclassed by 2 class(es).
  - Mapped Test Files: 10
- **Extensible class ShellComplete** (`base_class_hook` — `src/click/shell_completion.py`)
  - Symbols: `ShellComplete`, `get_completion_args`, `format_completion`
  - Rationale: Subclassed by 4 class(es); defines override hooks (get_completion_args, format_completion).
  - Mapped Test Files: 3
- **Extensible class ParamTypeInfoDict** (`base_class_hook` — `src/click/types.py`)
  - Symbols: `ParamTypeInfoDict`
  - Rationale: Subclassed by 4 class(es).
  - Mapped Test Files: 10
- **Extensible class ParamType** (`base_class_hook` — `src/click/types.py`)
  - Symbols: `ParamType`
  - Rationale: Subclassed by 7 class(es).
  - Mapped Test Files: 10
- **Extensible class IntParamType** (`base_class_hook` — `src/click/types.py`)
  - Symbols: `IntParamType`
  - Rationale: Subclassed by 1 class(es).
  - Mapped Test Files: 10
- **Extensible class FloatParamType** (`base_class_hook` — `src/click/types.py`)
  - Symbols: `FloatParamType`
  - Rationale: Subclassed by 1 class(es).
  - Mapped Test Files: 10
- **Feature module click.core** (`feature_module` — `src/click/core.py`)
  - Symbols: `ParameterSource`, `Context`, `Command`, `Group`, `CommandCollection`, `batch`
  - Rationale: Contains 3825 LOC, 11 classes, and 10 top-level functions with 25 mapped test file(s).
  - Mapped Test Files: 10
- **Feature module click.decorators** (`feature_module` — `src/click/decorators.py`)
  - Symbols: `pass_context`, `pass_obj`, `make_pass_decorator`, `pass_meta_key`, `command`
  - Rationale: Contains 625 LOC, 0 classes, and 14 top-level functions with 29 mapped test file(s).
  - Mapped Test Files: 10
- **Feature module click.exceptions** (`feature_module` — `src/click/exceptions.py`)
  - Symbols: `ClickException`, `UsageError`, `BadParameter`, `MissingParameter`, `NoSuchOption`
  - Rationale: Contains 378 LOC, 12 classes, and 2 top-level functions with 15 mapped test file(s).
  - Mapped Test Files: 10
- **Feature module click.formatting** (`feature_module` — `src/click/formatting.py`)
  - Symbols: `HelpFormatter`, `measure_table`, `iter_rows`, `wrap_text`, `join_options`
  - Rationale: Contains 320 LOC, 1 classes, and 4 top-level functions with 2 mapped test file(s).
  - Mapped Test Files: 2
- **Feature module click.globals** (`feature_module` — `src/click/globals.py`)
  - Symbols: `get_current_context`, `push_context`, `pop_context`, `resolve_color_default`
  - Rationale: Contains 67 LOC, 0 classes, and 4 top-level functions with 3 mapped test file(s).
  - Mapped Test Files: 3
- **Feature module click.parser** (`feature_module` — `src/click/parser.py`)
  - Symbols: `_Option`, `_Argument`, `_ParsingState`, `_OptionParser`, `_unpack_args`, `_split_opt`
  - Rationale: Contains 533 LOC, 4 classes, and 4 top-level functions with 2 mapped test file(s).
  - Mapped Test Files: 2
- **Feature module click.shell_completion** (`feature_module` — `src/click/shell_completion.py`)
  - Symbols: `CompletionItem`, `ShellComplete`, `BashComplete`, `ZshComplete`, `FishComplete`, `shell_complete`
  - Rationale: Contains 796 LOC, 7 classes, and 9 top-level functions with 3 mapped test file(s).
  - Mapped Test Files: 3
- **Feature module click.termui** (`feature_module` — `src/click/termui.py`)
  - Symbols: `hidden_prompt_func`, `prompt`, `confirm`, `get_pager_file`, `echo_via_pager`
  - Rationale: Contains 1024 LOC, 0 classes, and 20 top-level functions with 13 mapped test file(s).
  - Mapped Test Files: 10
- **Feature module click.testing** (`feature_module` — `src/click/testing.py`)
  - Symbols: `EchoingStdin`, `BytesIOCopy`, `StreamMixer`, `Result`, `CliRunner`, `make_input_stream`
  - Rationale: Contains 796 LOC, 7 classes, and 2 top-level functions with 4 mapped test file(s).
  - Mapped Test Files: 4
- **Feature module click.types** (`feature_module` — `src/click/types.py`)
  - Symbols: `ParamTypeInfoDict`, `ParamType`, `CompositeParamType`, `FuncParamType`, `UnprocessedParamType`, `convert_type`
  - Rationale: Contains 1437 LOC, 24 classes, and 3 top-level functions with 25 mapped test file(s).
  - Mapped Test Files: 10
- **Feature module click.utils** (`feature_module` — `src/click/utils.py`)
  - Symbols: `make_str`, `echo`, `open_file`, `format_filename`, `get_app_dir`
  - Rationale: Contains 676 LOC, 3 classes, and 13 top-level functions with 35 mapped test file(s).
  - Mapped Test Files: 10
