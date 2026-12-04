"""Pydantic models for Module B: Repository Analysis Engine."""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class DirectorySummary(BaseModel):
    """Summary of files grouped by directory and category."""

    total_files: int = 0
    total_directories: int = 0
    counts_by_category: dict[str, int] = Field(default_factory=dict)
    top_level_entries: list[str] = Field(default_factory=list)
    directories: dict[str, list[str]] = Field(default_factory=dict)
    source_files: list[str] = Field(default_factory=list)
    test_files: list[str] = Field(default_factory=list)
    doc_files: list[str] = Field(default_factory=list)
    example_files: list[str] = Field(default_factory=list)
    config_files: list[str] = Field(default_factory=list)
    other_files: list[str] = Field(default_factory=list)


class FunctionSymbol(BaseModel):
    """AST-extracted metadata for a Python function or method."""

    name: str
    signature: str
    line_start: int
    line_end: int
    is_async: bool = False
    is_public: bool = True
    decorators: list[str] = Field(default_factory=list)
    return_annotation: str | None = None
    docstring_summary: str = ""
    raises_not_implemented: bool = False


class ClassSymbol(BaseModel):
    """AST-extracted metadata for a Python class."""

    name: str
    bases: list[str] = Field(default_factory=list)
    line_start: int
    line_end: int
    is_public: bool = True
    is_exception: bool = False
    decorators: list[str] = Field(default_factory=list)
    class_attributes: list[str] = Field(default_factory=list)
    methods: list[FunctionSymbol] = Field(default_factory=list)
    docstring_summary: str = ""


class ModuleAnalysis(BaseModel):
    """Detailed AST and import analysis of a single Python source module."""

    file_path: str
    module_name: str
    loc: int
    docstring_summary: str = ""
    internal_imports: list[str] = Field(default_factory=list)
    external_imports: list[str] = Field(default_factory=list)
    stdlib_imports: list[str] = Field(default_factory=list)
    exported_symbols: list[str] = Field(default_factory=list)
    module_constants: list[str] = Field(default_factory=list)
    classes: list[ClassSymbol] = Field(default_factory=list)
    functions: list[FunctionSymbol] = Field(default_factory=list)
    parse_error: str | None = None


class PublicAPISurface(BaseModel):
    """Catalog of public entry-point exports, classes, and functions."""

    package_name: str
    root_exports: list[str] = Field(default_factory=list)
    deprecated_dynamic_exports: list[str] = Field(default_factory=list)
    public_classes: list[str] = Field(default_factory=list)
    public_functions: list[str] = Field(default_factory=list)
    total_public_symbols: int = 0


class DependencyProfile(BaseModel):
    """Parsed dependency metadata and import usage profile."""

    requires_python: str | None = None
    build_backend: str | None = None
    runtime_dependencies: list[str] = Field(default_factory=list)
    dependency_groups: dict[str, list[str]] = Field(default_factory=dict)
    optional_dependencies: dict[str, list[str]] = Field(default_factory=dict)
    third_party_imports_detected: list[str] = Field(default_factory=list)
    stdlib_imports_detected: list[str] = Field(default_factory=list)
    internal_import_graph: dict[str, list[str]] = Field(default_factory=dict)


class TestFileAnalysis(BaseModel):
    """AST summary of a single test module."""

    file_path: str
    loc: int
    test_functions: list[str] = Field(default_factory=list)
    test_classes: list[str] = Field(default_factory=list)
    fixtures: list[str] = Field(default_factory=list)
    markers_used: list[str] = Field(default_factory=list)
    referenced_modules: list[str] = Field(default_factory=list)
    referenced_symbols: list[str] = Field(default_factory=list)
    parse_error: str | None = None


class TestSuiteProfile(BaseModel):
    """Aggregated overview of existing repository tests and module mappings."""

    total_test_files: int = 0
    total_test_functions: int = 0
    total_test_classes: int = 0
    total_fixtures: int = 0
    pytest_testpaths: list[str] = Field(default_factory=list)
    pytest_addopts: str | None = None
    pytest_markers: list[str] = Field(default_factory=list)
    module_to_test_files: dict[str, list[str]] = Field(default_factory=dict)
    test_files: list[TestFileAnalysis] = Field(default_factory=list)


class ExtensionPoint(BaseModel):
    """Identified architectural hook or module suitable for new feature development."""

    title: str
    category: str
    module_name: str
    file_path: str
    symbols: list[str] = Field(default_factory=list)
    rationale: str
    related_test_files: list[str] = Field(default_factory=list)


class RepositoryAnalysisReport(BaseModel):
    """Complete Phase 2 repository architecture and extension-point report."""

    repo_name: str
    base_commit_sha: str
    analyzed_at: str = Field(default_factory=utc_now_iso)
    directory_summary: DirectorySummary
    dependencies: DependencyProfile
    public_api: PublicAPISurface
    modules: list[ModuleAnalysis] = Field(default_factory=list)
    test_suite: TestSuiteProfile
    extension_points: list[ExtensionPoint] = Field(default_factory=list)
    parse_errors: list[dict[str, str]] = Field(default_factory=list)
