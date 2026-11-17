"""Library regression tests must remain importable without the GUI package."""
from __future__ import annotations

import ast
from pathlib import Path


def test_library_tests_do_not_import_gui():
    for path in Path(__file__).parent.glob('test_*.py'):
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all(name.name != 'gui' and not name.name.startswith('gui.')
                           for name in node.names), path.name
            elif isinstance(node, ast.ImportFrom):
                assert not (node.module == 'gui' or (node.module or '').startswith('gui.')), path.name
