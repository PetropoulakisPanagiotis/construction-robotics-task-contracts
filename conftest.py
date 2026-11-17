"""Shared, read-only test fixtures and explicit integration-test classification."""
from __future__ import annotations

import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / 'src' / 'transport_schema' / 'examples'
GUI_TESTS = ROOT / 'gui' / 'tests'
INTEGRATION_MODULES = frozenset({
    'test_integrated_contracts.py',
    'test_checkpoint_evidence_replay.py',
    'test_cli_all_contract_snapshots.py',
    'test_cli_domain_adapters.py',
    'test_cli_examples_and_json_patch.py',
    'test_domain_apis_cli.py',
    'test_generic_backbone_cli.py',
    'test_task_and_feedback_integration.py',
})


@pytest.fixture
def contract_example():
    """Load an independent mutable copy of a packaged example contract."""
    def load(relative_path: str) -> object:
        path = EXAMPLES / relative_path
        if path.resolve() != EXAMPLES.resolve() and EXAMPLES.resolve() not in path.resolve().parents:
            raise ValueError('Example must remain inside the examples directory')
        return json.loads(path.read_text(encoding='utf-8'))
    return load


@pytest.fixture
def workspace_entry():
    """Wrap a contract as a browser-workspace entry without mutating the input."""
    def make(kind: str, value: object, *, identity: str = 'test', path: str = 'test.json') -> dict:
        return {'id': identity, 'kind': kind, 'path': path,
                'text': json.dumps(value, allow_nan=False)}
    return make


def pytest_collection_modifyitems(items):
    """Separate GUI and cross-component tests without changing their assertions."""
    for item in items:
        path = Path(str(item.path)).resolve()
        if path == GUI_TESTS or GUI_TESTS in path.parents or path.name in INTEGRATION_MODULES:
            item.add_marker(pytest.mark.integration)
