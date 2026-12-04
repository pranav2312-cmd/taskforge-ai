"""Module B: Repository Analysis Engine for TaskForge AI.

Performs read-only static and Python AST analysis on the pristine base
repository to catalog directory structure, modules, classes, functions,
public APIs, dependencies, existing tests, and architectural extension points.
"""

from __future__ import annotations

import ast
import json
import logging
import os
import re
import sys
import tomllib
from collections import defaultdict
from pathlib import Path

from config.settings import AppConfig
from models.analysis import (
    ClassSymbol,
    DependencyProfile,
    DirectorySummary,
    ExtensionPoint,
    FunctionSymbol,
    ModuleAnalysis,
    PublicAPISurface,
    RepositoryAnalysisReport,
    TestFileAnalysis,
    TestSuiteProfile,
)
from pipeline.repository_manager import RepositoryManager

logger = logging.getLogger("taskforge.repository_analyzer")

_IGNORED_DIRS = frozenset(
    {
        ".git",
        ".github",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".nox",
        ".hypothesis",
        ".eggs",
        "htmlcov",
        "build",
        "dist",
        "node_modules",
    }
)


def _is_ignored_dir(name: str) -> bool:
    """Return True if a directory should be excluded from repository analysis."""
    return name in _IGNORED_DIRS or name.endswith(".egg-info")

_DOC_EXTENSIONS = frozenset({".md", ".rst", ".txt"})
_CONFIG_FILENAMES = frozenset(
    {
        "pyproject.toml",
        "setup.py",
        "setup.cfg",
        "tox.ini",
        ".pre-commit-config.yaml",
        ".editorconfig",
        ".readthedocs.yaml",
        "uv.lock",
    }
)
_STDLIB_MODULES: frozenset[str] = getattr(sys, "stdlib_module_names", frozenset())


class RepositoryAnalysisError(RuntimeError):
    """Raised when repository analysis cannot proceed."""


class RepositoryAnalyzer:
    """Static and AST analyzer for Python repositories."""

    def __init__(self, config: AppConfig, repo_manager: RepositoryManager | None = None) -> None:
        """Initialize RepositoryAnalyzer with application config and repository manager."""
        self.config = config
        self.repo_manager = repo_manager or RepositoryManager(config)
        self.repo_dir = config.repo_local_dir

    @staticmethod
    def _first_docstring_line(node: ast.AST) -> str:
        """Return the collapsed first sentence/line of an AST node's docstring."""
        doc = ast.get_docstring(node)  # type: ignore[arg-type]
        if not doc:
            return ""
        for raw_line in doc.splitlines():
            stripped = " ".join(raw_line.split())
            if stripped:
                return stripped[:200]
        return ""

    @staticmethod
    def _safe_unparse(node: ast.AST | None) -> str | None:
        """Unparse an AST expression safely to a compact single-line string."""
        if node is None:
            return None
        try:
            text = " ".join(ast.unparse(node).split())
            return text if len(text) <= 80 else f"{text[:77]}..."
        except Exception:
            return None

    @classmethod
    def _format_signature(cls, func_node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
        """Build a readable signature string for a function or method AST node."""
        args = func_node.args
        parts: list[str] = []

        # Positional-only and normal positional args share defaults aligned to the right.
        positional = list(args.posonlyargs) + list(args.args)
        num_pos_defaults = len(args.defaults)
        default_offset = len(positional) - num_pos_defaults

        for idx, arg in enumerate(positional):
            part = arg.arg
            ann = cls._safe_unparse(arg.annotation)
            if ann:
                part = f"{part}: {ann}"
            if idx >= default_offset:
                default_val = cls._safe_unparse(args.defaults[idx - default_offset])
                if default_val is not None:
                    part = f"{part} = {default_val}"
            parts.append(part)
            if args.posonlyargs and idx == len(args.posonlyargs) - 1:
                parts.append("/")

        if args.vararg:
            vararg_str = f"*{args.vararg.arg}"
            ann = cls._safe_unparse(args.vararg.annotation)
            if ann:
                vararg_str = f"{vararg_str}: {ann}"
            parts.append(vararg_str)
        elif args.kwonlyargs:
            parts.append("*")

        for kw_arg, kw_default in zip(args.kwonlyargs, args.kw_defaults):
            part = kw_arg.arg
            ann = cls._safe_unparse(kw_arg.annotation)
            if ann:
                part = f"{part}: {ann}"
            if kw_default is not None:
                default_val = cls._safe_unparse(kw_default)
                if default_val is not None:
                    part = f"{part} = {default_val}"
            parts.append(part)

        if args.kwarg:
            kwarg_str = f"**{args.kwarg.arg}"
            ann = cls._safe_unparse(args.kwarg.annotation)
            if ann:
                kwarg_str = f"{kwarg_str}: {ann}"
            parts.append(kwarg_str)

        ret_ann = cls._safe_unparse(func_node.returns)
        sig = f"({', '.join(parts)})"
        return f"{sig} -> {ret_ann}" if ret_ann else sig

    @staticmethod
    def _raises_not_implemented(func_node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
        """Return True if the function body explicitly raises NotImplementedError."""
        for node in ast.walk(func_node):
            if isinstance(node, ast.Raise) and node.exc is not None:
                exc = node.exc
                if isinstance(exc, ast.Name) and exc.id == "NotImplementedError":
                    return True
                if isinstance(exc, ast.Call) and isinstance(exc.func, ast.Name) and exc.func.id == "NotImplementedError":
                    return True
        return False

    @classmethod
    def _extract_function(cls, node: ast.FunctionDef | ast.AsyncFunctionDef) -> FunctionSymbol:
        """Convert a function/method AST node into a FunctionSymbol."""
        decorators = [d for dec in node.decorator_list if (d := cls._safe_unparse(dec)) is not None]
        return FunctionSymbol(
            name=node.name,
            signature=cls._format_signature(node),
            line_start=node.lineno,
            line_end=getattr(node, "end_lineno", node.lineno) or node.lineno,
            is_async=isinstance(node, ast.AsyncFunctionDef),
            is_public=not node.name.startswith("_"),
            decorators=decorators,
            return_annotation=cls._safe_unparse(node.returns),
            docstring_summary=cls._first_docstring_line(node),
            raises_not_implemented=cls._raises_not_implemented(node),
        )

    @staticmethod
    def _is_overload(decorators: list[str]) -> bool:
        """Return True if a function's decorators indicate a typing.overload stub."""
        return any(dec == "overload" or dec.endswith(".overload") for dec in decorators)

    @classmethod
    def _extract_class(cls, node: ast.ClassDef) -> ClassSymbol:
        """Convert a ClassDef AST node into a ClassSymbol."""
        bases = [b for base in node.bases if (b := cls._safe_unparse(base)) is not None]
        decorators = [d for dec in node.decorator_list if (d := cls._safe_unparse(dec)) is not None]

        class_attrs: list[str] = []
        methods: list[FunctionSymbol] = []
        for child in node.body:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                func_sym = cls._extract_function(child)
                if not cls._is_overload(func_sym.decorators):
                    methods.append(func_sym)
            elif isinstance(child, ast.Assign):
                for target in child.targets:
                    if isinstance(target, ast.Name) and not target.id.startswith("_"):
                        class_attrs.append(target.id)
            elif isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name):
                if not child.target.id.startswith("_"):
                    class_attrs.append(child.target.id)

        is_exception = any(
            base.endswith(("Exception", "Error", "BaseException"))
            for base in bases
        )
        return ClassSymbol(
            name=node.name,
            bases=bases,
            line_start=node.lineno,
            line_end=getattr(node, "end_lineno", node.lineno) or node.lineno,
            is_public=not node.name.startswith("_"),
            is_exception=is_exception,
            decorators=decorators,
            class_attributes=sorted(set(class_attrs)),
            methods=methods,
            docstring_summary=cls._first_docstring_line(node),
        )

    def _scan_directory_structure(self) -> tuple[DirectorySummary, list[str]]:
        """Walk repository files, categorize them, and discover top-level Python packages."""
        source_files: list[str] = []
        test_files: list[str] = []
        doc_files: list[str] = []
        example_files: list[str] = []
        config_files: list[str] = []
        other_files: list[str] = []
        directories: dict[str, list[str]] = defaultdict(list)
        counts_by_category: dict[str, int] = defaultdict(int)
        total_files = 0
        total_dirs = 0

        top_level_entries = sorted(
            entry.name
            for entry in self.repo_dir.iterdir()
            if not _is_ignored_dir(entry.name)
        )

        for root, dirs, files in os.walk(self.repo_dir):
            dirs[:] = sorted(d for d in dirs if not _is_ignored_dir(d))
            rel_root = Path(root).relative_to(self.repo_dir)
            dir_key = "." if rel_root == Path(".") else rel_root.as_posix()
            if rel_root != Path("."):
                total_dirs += 1

            for file_name in sorted(files):
                total_files += 1
                rel_path = (rel_root / file_name).as_posix() if rel_root != Path(".") else file_name
                directories[dir_key].append(file_name)
                parts = rel_path.split("/")
                suffix = Path(file_name).suffix.lower()

                if parts[0] == "tests" or (file_name.startswith("test_") and suffix == ".py"):
                    category = "test"
                    test_files.append(rel_path)
                elif parts[0] == "docs" or (suffix in _DOC_EXTENSIONS and parts[0] not in ("src", "examples")):
                    category = "docs"
                    doc_files.append(rel_path)
                elif parts[0] == "examples":
                    category = "examples"
                    example_files.append(rel_path)
                elif file_name in _CONFIG_FILENAMES or parts[0] == "requirements":
                    category = "config"
                    config_files.append(rel_path)
                elif suffix == ".py":
                    category = "source"
                    source_files.append(rel_path)
                else:
                    category = "other"
                    other_files.append(rel_path)

                counts_by_category[category] += 1

        # Discover primary package names (supports src/<pkg>/__init__.py and flat <pkg>/__init__.py).
        package_names: list[str] = []
        src_dir = self.repo_dir / "src"
        search_root = src_dir if src_dir.is_dir() else self.repo_dir
        for candidate in sorted(search_root.iterdir()):
            if (
                candidate.is_dir()
                and not _is_ignored_dir(candidate.name)
                and candidate.name not in ("tests", "docs", "examples")
                and (candidate / "__init__.py").exists()
            ):
                package_names.append(candidate.name)

        summary = DirectorySummary(
            total_files=total_files,
            total_directories=total_dirs,
            counts_by_category=dict(sorted(counts_by_category.items())),
            top_level_entries=top_level_entries,
            directories={k: v for k, v in sorted(directories.items())},
            source_files=source_files,
            test_files=test_files,
            doc_files=doc_files,
            example_files=example_files,
            config_files=config_files,
            other_files=other_files,
        )
        return summary, package_names

    @staticmethod
    def _file_to_module_name(rel_path: str) -> str:
        """Convert a relative Python source path (e.g. src/click/core.py) to dotted module name."""
        path = Path(rel_path)
        parts = list(path.parts)
        if parts and parts[0] == "src":
            parts = parts[1:]
        if parts and parts[-1] == "__init__.py":
            parts = parts[:-1]
        elif parts:
            parts[-1] = Path(parts[-1]).stem
        return ".".join(parts)

    @staticmethod
    def _extract_all_list(tree: ast.Module) -> list[str]:
        """Extract string names from module-level __all__ if statically defined."""
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "__all__":
                        if isinstance(node.value, (ast.List, ast.Tuple)):
                            return [
                                elt.value
                                for elt in node.value.elts
                                if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                            ]
        return []

    @staticmethod
    def _extract_reexports_and_dynamic(tree: ast.Module) -> tuple[list[str], list[str]]:
        """Extract explicit `from .x import y as y` re-exports and __getattr__ string names."""
        reexports: list[str] = []
        dynamic_exports: list[str] = []

        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.level > 0:
                for alias in node.names:
                    exported_name = alias.asname or alias.name
                    if exported_name != "*" and not exported_name.startswith("_"):
                        reexports.append(exported_name)
            elif isinstance(node, ast.FunctionDef) and node.name == "__getattr__":
                for subnode in ast.walk(node):
                    if isinstance(subnode, ast.Compare):
                        if (
                            isinstance(subnode.left, ast.Name)
                            and len(subnode.comparators) == 1
                            and isinstance(subnode.comparators[0], ast.Constant)
                            and isinstance(subnode.comparators[0].value, str)
                        ):
                            dynamic_exports.append(subnode.comparators[0].value)

        return sorted(set(reexports)), sorted(set(dynamic_exports))

    def _analyze_source_module(
        self,
        rel_path: str,
        package_names: set[str],
    ) -> ModuleAnalysis:
        """Analyze a single Python source file using the ast module."""
        full_path = self.repo_dir / rel_path
        module_name = self._file_to_module_name(rel_path)
        try:
            source_text = full_path.read_text(encoding="utf-8", errors="replace")
            loc = len(source_text.splitlines())
            tree = ast.parse(source_text, filename=rel_path)
        except SyntaxError as exc:
            logger.warning("Failed to parse source file %s: %s", rel_path, exc)
            return ModuleAnalysis(
                file_path=rel_path,
                module_name=module_name,
                loc=len(source_text.splitlines()) if "source_text" in locals() else 0,
                parse_error=f"SyntaxError at line {exc.lineno}: {exc.msg}",
            )
        except (ValueError, OSError) as exc:
            logger.warning("Failed to read/parse source file %s: %s", rel_path, exc)
            return ModuleAnalysis(
                file_path=rel_path,
                module_name=module_name,
                loc=0,
                parse_error=f"{type(exc).__name__}: {exc}",
            )

        internal_imports: set[str] = set()
        external_imports: set[str] = set()
        stdlib_imports: set[str] = set()
        classes: list[ClassSymbol] = []
        functions: list[FunctionSymbol] = []
        constants: list[str] = []

        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top_pkg = alias.name.split(".")[0]
                    if top_pkg in package_names:
                        internal_imports.add(alias.name)
                    elif top_pkg in _STDLIB_MODULES:
                        stdlib_imports.add(top_pkg)
                    else:
                        external_imports.add(top_pkg)
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    target = node.module or "."
                    internal_imports.add(f"{'.' * node.level}{target if target != '.' else ''}")
                elif node.module:
                    top_pkg = node.module.split(".")[0]
                    if top_pkg in package_names:
                        internal_imports.add(node.module)
                    elif top_pkg in _STDLIB_MODULES:
                        stdlib_imports.add(top_pkg)
                    else:
                        external_imports.add(top_pkg)
            elif isinstance(node, ast.ClassDef):
                classes.append(self._extract_class(node))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                func_sym = self._extract_function(node)
                if not self._is_overload(func_sym.decorators):
                    functions.append(func_sym)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id.isupper() and not target.id.startswith("_"):
                        constants.append(target.id)

        all_exports = self._extract_all_list(tree)
        reexports, _ = self._extract_reexports_and_dynamic(tree)
        if all_exports:
            exported = all_exports
        elif reexports:
            exported = reexports
        else:
            exported = sorted(
                [c.name for c in classes if c.is_public]
                + [f.name for f in functions if f.is_public]
                + constants
            )

        return ModuleAnalysis(
            file_path=rel_path,
            module_name=module_name,
            loc=loc,
            docstring_summary=self._first_docstring_line(tree),
            internal_imports=sorted(internal_imports),
            external_imports=sorted(external_imports),
            stdlib_imports=sorted(stdlib_imports),
            exported_symbols=exported,
            module_constants=sorted(set(constants)),
            classes=classes,
            functions=functions,
        )

    def _inspect_dependencies(
        self,
        modules: list[ModuleAnalysis],
    ) -> tuple[DependencyProfile, dict[str, object]]:
        """Inspect pyproject.toml and detected source imports."""
        pyproject_data: dict[str, object] = {}
        pyproject_path = self.repo_dir / "pyproject.toml"
        if pyproject_path.exists():
            with pyproject_path.open("rb") as fh:
                pyproject_data = tomllib.load(fh)

        project_meta = pyproject_data.get("project", {})
        if not isinstance(project_meta, dict):
            project_meta = {}
        build_system = pyproject_data.get("build-system", {})
        if not isinstance(build_system, dict):
            build_system = {}

        dep_groups_raw = pyproject_data.get("dependency-groups", {})
        dep_groups: dict[str, list[str]] = {}
        if isinstance(dep_groups_raw, dict):
            for key, val in dep_groups_raw.items():
                if isinstance(val, list):
                    dep_groups[key] = [str(item) for item in val if isinstance(item, str)]

        opt_deps_raw = project_meta.get("optional-dependencies", {})
        opt_deps: dict[str, list[str]] = {}
        if isinstance(opt_deps_raw, dict):
            for key, val in opt_deps_raw.items():
                if isinstance(val, list):
                    opt_deps[key] = [str(item) for item in val if isinstance(item, str)]

        third_party: set[str] = set()
        stdlib: set[str] = set()
        internal_graph: dict[str, list[str]] = {}
        for mod in modules:
            third_party.update(mod.external_imports)
            stdlib.update(mod.stdlib_imports)
            if mod.internal_imports:
                internal_graph[mod.module_name] = mod.internal_imports

        runtime_deps = project_meta.get("dependencies", [])
        if not isinstance(runtime_deps, list):
            runtime_deps = []

        profile = DependencyProfile(
            requires_python=(
                str(project_meta["requires-python"])
                if "requires-python" in project_meta
                else None
            ),
            build_backend=(
                str(build_system["build-backend"])
                if "build-backend" in build_system
                else None
            ),
            runtime_dependencies=[str(d) for d in runtime_deps],
            dependency_groups=dep_groups,
            optional_dependencies=opt_deps,
            third_party_imports_detected=sorted(third_party),
            stdlib_imports_detected=sorted(stdlib),
            internal_import_graph=dict(sorted(internal_graph.items())),
        )
        return profile, pyproject_data

    def _build_public_api_surface(
        self,
        package_names: list[str],
        modules: list[ModuleAnalysis],
    ) -> PublicAPISurface:
        """Aggregate root package exports and all public classes/functions."""
        primary_pkg = package_names[0] if package_names else self.config.repository.name.split("/")[-1]
        root_exports: list[str] = []
        deprecated_dynamic: list[str] = []

        for mod in modules:
            if mod.module_name == primary_pkg and not mod.parse_error:
                full_path = self.repo_dir / mod.file_path
                try:
                    tree = ast.parse(full_path.read_text(encoding="utf-8", errors="replace"))
                    reexports, dynamic = self._extract_reexports_and_dynamic(tree)
                    all_exports = self._extract_all_list(tree)
                    root_exports = all_exports or reexports or mod.exported_symbols
                    deprecated_dynamic = dynamic
                except (SyntaxError, ValueError, OSError) as exc:
                    logger.warning("Failed to parse package __init__ %s: %s", mod.file_path, exc)
                break

        public_classes: list[str] = []
        public_functions: list[str] = []
        for mod in modules:
            for cls in mod.classes:
                if cls.is_public:
                    public_classes.append(f"{mod.module_name}.{cls.name}")
            for func in mod.functions:
                if func.is_public:
                    public_functions.append(f"{mod.module_name}.{func.name}")

        total = len(set(root_exports) | set(public_classes) | set(public_functions))
        return PublicAPISurface(
            package_name=primary_pkg,
            root_exports=sorted(set(root_exports)),
            deprecated_dynamic_exports=deprecated_dynamic,
            public_classes=sorted(public_classes),
            public_functions=sorted(public_functions),
            total_public_symbols=total,
        )

    def _analyze_test_file(
        self,
        rel_path: str,
        package_names: set[str],
        symbol_to_module: dict[str, str],
        module_stems: dict[str, str],
    ) -> TestFileAnalysis:
        """Analyze a test file with AST to extract tests, fixtures, markers, and module links."""
        full_path = self.repo_dir / rel_path
        try:
            text = full_path.read_text(encoding="utf-8", errors="replace")
            loc = len(text.splitlines())
            tree = ast.parse(text, filename=rel_path)
        except SyntaxError as exc:
            logger.warning("Failed to parse test file %s: %s", rel_path, exc)
            return TestFileAnalysis(
                file_path=rel_path,
                loc=len(text.splitlines()) if "text" in locals() else 0,
                parse_error=f"SyntaxError at line {exc.lineno}: {exc.msg}",
            )
        except (ValueError, OSError) as exc:
            logger.warning("Failed to read/parse test file %s: %s", rel_path, exc)
            return TestFileAnalysis(
                file_path=rel_path,
                loc=0,
                parse_error=f"{type(exc).__name__}: {exc}",
            )

        test_functions: list[str] = []
        test_classes: list[str] = []
        fixtures: list[str] = []
        markers: set[str] = set()
        referenced_modules: set[str] = set()
        referenced_symbols: set[str] = set()

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                dec_strs = [d for dec in node.decorator_list if (d := self._safe_unparse(dec)) is not None]
                for dec_str in dec_strs:
                    if "fixture" in dec_str:
                        fixtures.append(node.name)
                    if "pytest.mark." in dec_str:
                        mark_name = dec_str.split("pytest.mark.", 1)[1].split("(", 1)[0]
                        markers.add(mark_name)
                if node.name.startswith("test_"):
                    test_functions.append(node.name)
            elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                test_classes.append(node.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in package_names:
                        referenced_modules.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in package_names:
                    referenced_modules.add(node.module)
                    for alias in node.names:
                        if alias.name != "*":
                            referenced_symbols.add(alias.name)
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                if node.value.id in package_names:
                    referenced_symbols.add(node.attr)

        # Map symbol references and test filename/directory clues to source modules.
        for sym in referenced_symbols:
            if sym in symbol_to_module:
                referenced_modules.add(symbol_to_module[sym])

        path_tokens = re.split(r"[/._]", Path(rel_path).with_suffix("").as_posix())
        for token in path_tokens:
            if token in module_stems:
                referenced_modules.add(module_stems[token])

        return TestFileAnalysis(
            file_path=rel_path,
            loc=loc,
            test_functions=sorted(set(test_functions)),
            test_classes=sorted(set(test_classes)),
            fixtures=sorted(set(fixtures)),
            markers_used=sorted(markers),
            referenced_modules=sorted(referenced_modules),
            referenced_symbols=sorted(referenced_symbols),
        )

    def _inspect_tests(
        self,
        test_file_paths: list[str],
        package_names: list[str],
        modules: list[ModuleAnalysis],
        pyproject_data: dict[str, object],
    ) -> TestSuiteProfile:
        """Analyze all test files and map them back to source modules."""
        symbol_to_module: dict[str, str] = {}
        module_stems: dict[str, str] = {}
        for mod in modules:
            stem = Path(mod.file_path).stem
            if stem != "__init__":
                module_stems[stem] = mod.module_name
            for cls in mod.classes:
                if cls.is_public:
                    symbol_to_module.setdefault(cls.name, mod.module_name)
            for func in mod.functions:
                if func.is_public:
                    symbol_to_module.setdefault(func.name, mod.module_name)

        pkg_set = set(package_names)
        analyzed_tests = [
            self._analyze_test_file(path, pkg_set, symbol_to_module, module_stems)
            for path in test_file_paths
        ]

        module_to_tests: dict[str, list[str]] = defaultdict(list)
        for tf in analyzed_tests:
            for mod_name in tf.referenced_modules:
                module_to_tests[mod_name].append(tf.file_path)

        pytest_ini = (
            pyproject_data.get("tool", {}).get("pytest", {}).get("ini_options", {})
            if isinstance(pyproject_data.get("tool"), dict)
            else {}
        )
        if not isinstance(pytest_ini, dict):
            pytest_ini = {}

        raw_testpaths = pytest_ini.get("testpaths", [])
        raw_markers = pytest_ini.get("markers", [])

        return TestSuiteProfile(
            total_test_files=len(analyzed_tests),
            total_test_functions=sum(len(t.test_functions) for t in analyzed_tests),
            total_test_classes=sum(len(t.test_classes) for t in analyzed_tests),
            total_fixtures=sum(len(t.fixtures) for t in analyzed_tests),
            pytest_testpaths=[str(p) for p in raw_testpaths] if isinstance(raw_testpaths, list) else [],
            pytest_addopts=str(pytest_ini["addopts"]) if "addopts" in pytest_ini else None,
            pytest_markers=[str(m) for m in raw_markers] if isinstance(raw_markers, list) else [],
            module_to_test_files={k: sorted(v) for k, v in sorted(module_to_tests.items())},
            test_files=analyzed_tests,
        )

    @staticmethod
    def _identify_extension_points(
        modules: list[ModuleAnalysis],
        test_suite: TestSuiteProfile,
    ) -> list[ExtensionPoint]:
        """Identify architectural hooks, base classes, and feature modules from AST data."""
        extension_points: list[ExtensionPoint] = []
        subclass_map: dict[str, list[str]] = defaultdict(list)

        for mod in modules:
            for cls in mod.classes:
                for base in cls.bases:
                    base_short = base.split(".")[-1].split("[")[0]
                    subclass_map[base_short].append(f"{mod.module_name}.{cls.name}")

        # 1. Extensible base classes & hook methods (NotImplementedError or subclassed internally).
        for mod in modules:
            related_tests = test_suite.module_to_test_files.get(mod.module_name, [])
            for cls in mod.classes:
                if not cls.is_public or cls.is_exception:
                    continue
                hook_methods = [m.name for m in cls.methods if m.raises_not_implemented]
                subclasses = subclass_map.get(cls.name, [])
                factory_attrs = [a for a in cls.class_attributes if a.endswith("_class")]

                if hook_methods or len(subclasses) >= 1 or factory_attrs:
                    reasons: list[str] = []
                    if subclasses:
                        reasons.append(f"subclassed by {len(subclasses)} class(es)")
                    if hook_methods:
                        reasons.append(f"defines override hooks ({', '.join(hook_methods[:4])})")
                    if factory_attrs:
                        reasons.append(f"exposes class factories ({', '.join(factory_attrs)})")
                    extension_points.append(
                        ExtensionPoint(
                            title=f"Extensible class {cls.name}",
                            category="base_class_hook",
                            module_name=mod.module_name,
                            file_path=mod.file_path,
                            symbols=[cls.name, *hook_methods[:5], *factory_attrs],
                            rationale="; ".join(reasons).capitalize() + ".",
                            related_test_files=related_tests[:10],
                        )
                    )

        # 2. High-surface feature modules suitable for new standalone or behavioral features.
        for mod in modules:
            if mod.file_path.endswith("__init__.py") or Path(mod.file_path).name.startswith("_"):
                continue
            public_count = sum(1 for c in mod.classes if c.is_public) + sum(1 for f in mod.functions if f.is_public)
            if public_count >= 3 or mod.loc >= 200:
                related_tests = test_suite.module_to_test_files.get(mod.module_name, [])
                top_symbols = (
                    [c.name for c in mod.classes if c.is_public][:5]
                    + [f.name for f in mod.functions if f.is_public][:5]
                )
                if not top_symbols:
                    top_symbols = (
                        [c.name for c in mod.classes][:5]
                        + [f.name for f in mod.functions][:5]
                    )
                extension_points.append(
                    ExtensionPoint(
                        title=f"Feature module {mod.module_name}",
                        category="feature_module",
                        module_name=mod.module_name,
                        file_path=mod.file_path,
                        symbols=top_symbols,
                        rationale=(
                            f"Contains {mod.loc} LOC, {len(mod.classes)} classes, and "
                            f"{len(mod.functions)} top-level functions with {len(related_tests)} mapped test file(s)."
                        ),
                        related_test_files=related_tests[:10],
                    )
                )

        return extension_points

    def save_reports(self, report: RepositoryAnalysisReport) -> dict[str, Path]:
        """Write split analysis artifacts under workspace/analysis/ and summary reports under reports/."""
        analysis_dir = self.config.analysis_dir
        analysis_dir.mkdir(parents=True, exist_ok=True)
        reports_dir = self.config.reports_dir
        reports_dir.mkdir(parents=True, exist_ok=True)

        header_meta = {
            "repo_name": report.repo_name,
            "base_commit_sha": report.base_commit_sha,
            "analyzed_at": report.analyzed_at,
        }

        file_structure_path = analysis_dir / "file_structure.json"
        api_inventory_path = analysis_dir / "api_inventory.json"
        dependency_report_path = analysis_dir / "dependency_report.json"
        test_inventory_path = analysis_dir / "test_inventory.json"
        arch_summary_path = analysis_dir / "architecture_summary.md"

        file_structure_path.write_text(
            json.dumps(
                {
                    **header_meta,
                    "directory_summary": report.directory_summary.model_dump(),
                    "parse_errors": report.parse_errors,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        api_inventory_path.write_text(
            json.dumps(
                {
                    **header_meta,
                    "public_api": report.public_api.model_dump(),
                    "modules": [mod.model_dump() for mod in report.modules],
                    "extension_points": [ep.model_dump() for ep in report.extension_points],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        dependency_report_path.write_text(
            json.dumps(
                {
                    **header_meta,
                    "dependencies": report.dependencies.model_dump(),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        test_inventory_path.write_text(
            json.dumps(
                {
                    **header_meta,
                    "test_suite": report.test_suite.model_dump(),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        lines = [
            "# Repository Architecture Summary",
            "",
            f"- **Repository**: `{report.repo_name}`",
            f"- **Base Commit SHA**: `{report.base_commit_sha}`",
            f"- **Analyzed At**: `{report.analyzed_at}`",
            f"- **Requires Python**: `{report.dependencies.requires_python or 'unspecified'}`",
            f"- **Build Backend**: `{report.dependencies.build_backend or 'unspecified'}`",
            f"- **Runtime Third-Party Dependencies**: {', '.join(report.dependencies.runtime_dependencies) or 'None (stdlib only)'}",
            "",
            "## Directory Structure Summary",
            "",
            f"- **Total Files**: `{report.directory_summary.total_files}` across `{report.directory_summary.total_directories}` subdirectories",
            f"- **Counts by Category**: `{report.directory_summary.counts_by_category}`",
            f"- **Top-Level Entries**: `{', '.join(report.directory_summary.top_level_entries)}`",
            "",
            "## Public API Surface",
            "",
            f"- **Primary Package**: `{report.public_api.package_name}`",
            f"- **Root Re-exports ({len(report.public_api.root_exports)})**: `{', '.join(report.public_api.root_exports[:30])}`"
            + (" ..." if len(report.public_api.root_exports) > 30 else ""),
            f"- **Public Classes**: `{len(report.public_api.public_classes)}`",
            f"- **Public Module Functions**: `{len(report.public_api.public_functions)}`",
            "",
            "## Source Modules Breakdown",
            "",
            "| Module | File | LOC | Classes | Functions | Public Exports |",
            "|---|---|---:|---:|---:|---:|",
        ]

        for mod in report.modules:
            lines.append(
                f"| `{mod.module_name}` | `{mod.file_path}` | {mod.loc} | "
                f"{len(mod.classes)} | {len(mod.functions)} | {len(mod.exported_symbols)} |"
            )

        lines.extend(
            [
                "",
                "## Existing Test Suite Overview",
                "",
                f"- **Test Files**: `{report.test_suite.total_test_files}`",
                f"- **Test Functions (`test_*`)**: `{report.test_suite.total_test_functions}`",
                f"- **Test Classes (`Test*`)**: `{report.test_suite.total_test_classes}`",
                f"- **Fixtures**: `{report.test_suite.total_fixtures}`",
                f"- **Pytest `addopts`**: `{report.test_suite.pytest_addopts or 'none'}`",
                "",
                "## Identified Extension Points",
                "",
            ]
        )

        for ep in report.extension_points:
            symbols_preview = ", ".join(f"`{s}`" for s in ep.symbols[:6]) or "none"
            lines.append(f"- **{ep.title}** (`{ep.category}` — `{ep.file_path}`)")
            lines.append(f"  - Symbols: {symbols_preview}")
            lines.append(f"  - Rationale: {ep.rationale}")
            lines.append(f"  - Mapped Test Files: {len(ep.related_test_files)}")

        if report.parse_errors:
            lines.extend(["", "## Parse Errors", ""])
            for err in report.parse_errors:
                lines.append(f"- `{err['file_path']}` ({err['kind']}): {err['error']}")

        markdown_content = "\n".join(lines) + "\n"
        arch_summary_path.write_text(markdown_content, encoding="utf-8")

        json_report_path = reports_dir / "repository_analysis.json"
        md_report_path = reports_dir / "repository_architecture_report.md"
        json_report_path.write_text(
            json.dumps(report.model_dump(), indent=2) + "\n",
            encoding="utf-8",
        )
        md_report_path.write_text(markdown_content, encoding="utf-8")

        return {
            "file_structure": file_structure_path,
            "api_inventory": api_inventory_path,
            "dependency_report": dependency_report_path,
            "test_inventory": test_inventory_path,
            "architecture_summary": arch_summary_path,
            "json_report": json_report_path,
            "markdown_report": md_report_path,
        }

    def analyze(self) -> tuple[RepositoryAnalysisReport, dict[str, Path]]:
        """Run full read-only AST & structural analysis on the clean base repository."""
        if not self.repo_dir.exists():
            raise RepositoryAnalysisError(
                f"Repository path does not exist: {self.repo_dir}. Run Phase 1 repo-setup first."
            )

        clean_before = self.repo_manager.verify_clean_working_tree(context="before repository analysis")
        if not clean_before.is_clean:
            raise RepositoryAnalysisError("Base repository must be clean before analysis.")

        head_sha = self.repo_manager.repo.head.commit.hexsha.lower()
        logger.info("Analyzing repository %s at commit %s", self.config.repository.name, head_sha)

        dir_summary, package_names = self._scan_directory_structure()
        pkg_set = set(package_names)
        modules = [
            self._analyze_source_module(rel_path, pkg_set)
            for rel_path in dir_summary.source_files
        ]
        dependencies, pyproject_data = self._inspect_dependencies(modules)
        public_api = self._build_public_api_surface(package_names, modules)
        test_suite = self._inspect_tests(dir_summary.test_files, package_names, modules, pyproject_data)
        extension_points = self._identify_extension_points(modules, test_suite)

        parse_errors: list[dict[str, str]] = []
        for mod in modules:
            if mod.parse_error:
                parse_errors.append(
                    {"file_path": mod.file_path, "kind": "source", "error": mod.parse_error}
                )
        for tf in test_suite.test_files:
            if tf.parse_error:
                parse_errors.append(
                    {"file_path": tf.file_path, "kind": "test", "error": tf.parse_error}
                )

        report = RepositoryAnalysisReport(
            repo_name=self.config.repository.name,
            base_commit_sha=head_sha,
            directory_summary=dir_summary,
            dependencies=dependencies,
            public_api=public_api,
            modules=modules,
            test_suite=test_suite,
            extension_points=extension_points,
            parse_errors=parse_errors,
        )
        report_paths = self.save_reports(report)
        self.repo_manager.verify_clean_working_tree(context="after repository analysis")
        logger.info(
            "Completed analysis: %d source modules, %d test files, %d extension points, %d parse errors",
            len(modules),
            test_suite.total_test_files,
            len(extension_points),
            len(parse_errors),
        )
        return report, report_paths
