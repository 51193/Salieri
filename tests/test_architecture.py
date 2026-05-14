"""Architecture guard tests — enforce layer dependency rules.

Core modules must not import from adapters, store, or server.
Adapters may import from core and store but not from server or other adapters.
"""

from __future__ import annotations

import ast
from pathlib import Path


def _collect_imports(module_path: Path) -> list[str]:
    """Parse a Python file and return all runtime import source names.

    Imports under ``if TYPE_CHECKING`` are excluded — they are compile-time
    only and do not create a runtime dependency.
    """
    tree = ast.parse(module_path.read_text())
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.append(node.module)
    return imports


def _collect_runtime_imports(module_path: Path) -> list[str]:
    """Return imports that are NOT under ``if TYPE_CHECKING`` guard.

    Walks the AST and tracks whether each node is inside a TYPE_CHECKING block.
    """
    tree = ast.parse(module_path.read_text())
    result: list[str] = []

    class TypeCheckingVisitor(ast.NodeVisitor):
        def __init__(self) -> None:
            self._in_type_checking = False

        def visit_If(self, node: ast.If) -> None:
            is_tc = self._is_type_checking_test(node.test)
            if is_tc:
                old = self._in_type_checking
                self._in_type_checking = True
                self.generic_visit(node)
                self._in_type_checking = old
            else:
                self.generic_visit(node)

        def visit_Import(self, node: ast.Import) -> None:
            if not self._in_type_checking:
                result.extend(alias.name for alias in node.names)

        def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
            if not self._in_type_checking and node.module:
                result.append(node.module)

        @staticmethod
        def _is_type_checking_test(test: ast.expr) -> bool:
            if isinstance(test, ast.Name) and test.id == "TYPE_CHECKING":
                return True
            if isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING":
                return True
            return False

    TypeCheckingVisitor().visit(tree)
    return result


_SRC = Path(__file__).parent.parent / "src" / "salieri"


def _py_files(subdir: str) -> list[Path]:
    return sorted((_SRC / subdir).rglob("*.py"))


def _check_no_import_from(file_path: Path, forbidden_prefixes: tuple[str, ...]) -> None:
    imports = _collect_runtime_imports(file_path)
    for imp in imports:
        assert not imp.startswith(forbidden_prefixes), (
            f"{file_path.relative_to(_SRC)} imports forbidden {imp}"
        )


def _check_no_raw_import(file_path: Path, forbidden: tuple[str, ...]) -> None:
    for imp in _collect_runtime_imports(file_path):
        for f in forbidden:
            assert f not in imp.split("."), (
                f"{file_path.relative_to(_SRC)} imports forbidden {imp}"
            )


class TestCoreDoesNotImportAdapters:
    def test_core_no_adapter_imports(self) -> None:
        for f in _py_files("core"):
            _check_no_import_from(f, ("salieri.adapters.",))

    def test_core_no_store_imports(self) -> None:
        for f in _py_files("core"):
            _check_no_import_from(f, ("salieri.store.",))

    def test_core_no_infra_imports(self) -> None:
        for f in _py_files("core"):
            _check_no_raw_import(f, ("httpx", "aiosqlite", "websockets", "fastapi"))


class TestAdaptersDoNotImportServer:
    def test_adapters_no_server_imports(self) -> None:
        for f in _py_files("adapters"):
            _check_no_import_from(f, ("salieri.server.",))


class TestStoreDoesNotImportAdaptersOrCore:
    def test_store_no_adapter_imports(self) -> None:
        for f in _py_files("store"):
            _check_no_import_from(f, ("salieri.adapters.",))

    def test_store_no_unexpected_core_imports(self) -> None:
        allowed = {"salieri.core.message", "salieri.core.ports"}
        for f in _py_files("store"):
            for imp in _collect_runtime_imports(f):
                if imp.startswith("salieri.core."):
                    assert imp in allowed, (
                        f"{f.relative_to(_SRC)} imports unexpected core module {imp}"
                    )
