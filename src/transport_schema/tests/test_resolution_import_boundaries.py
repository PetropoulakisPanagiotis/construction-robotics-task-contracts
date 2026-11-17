"""Regression tests: canonical schema, actions, source types and engine imports."""
import importlib
import subprocess
import sys

from backbone_contracts.schema_registry import SchemaRegistry
from backbone_contracts.resolution.schema_index import SchemaNode, SchemaPathIndex
from backbone_contracts.resolution.consistency import ResolutionConsistencyChecker
from backbone_contracts.resolution.source_types import SourceValue, SourceUnavailable
from backbone_contracts.resolution.trusted_sources import TrustedSources
from backbone_contracts.resolution.engine import ResolutionEngine


def test_schema_index_canonical_module():
    idx = SchemaPathIndex(SchemaRegistry())
    assert idx.node('faults.status').schema
    assert idx.accepts('faults.status', 'UNKNOWN')
    assert 'robot_id' in idx.required_paths()
    assert SchemaNode.__module__ == 'backbone_contracts.resolution.schema_index'
    consistency = importlib.import_module('backbone_contracts.resolution.consistency')
    assert 'SchemaNode' not in vars(consistency)
    assert 'SchemaPathIndex' not in vars(consistency)


def test_source_types_canonical_module_and_config_audit():
    assert SourceValue.__module__ == 'backbone_contracts.resolution.source_types'
    assert SourceUnavailable.__module__ == 'backbone_contracts.resolution.source_types'
    sources = importlib.import_module('backbone_contracts.resolution.trusted_sources')
    assert 'SourceValue' not in vars(sources)
    assert 'SourceUnavailable' not in vars(sources)
    assert TrustedSources().document_type == 'robot_state'
    assert ResolutionConsistencyChecker().check().valid


def test_engine_is_only_public_resolver():
    api = importlib.import_module('backbone_contracts.resolution')
    root = importlib.import_module('backbone_contracts')
    engine = importlib.import_module('backbone_contracts.resolution.engine')
    assert api.ResolutionEngine is ResolutionEngine
    assert root.ResolutionEngine is ResolutionEngine
    assert 'RobotStateResolver' not in vars(api)
    assert 'RobotStateResolver' not in vars(root)
    assert 'RobotStateResolver' not in vars(engine)
    assert 'SourceValue' not in vars(api)
    assert 'SourceUnavailable' not in vars(api)
    assert 'ALLOWED_ACTIONS' not in vars(importlib.import_module('backbone_contracts.resolution.config'))
    assert ResolutionEngine(document_type='robot_state').contract.document_type == 'robot_state'


def test_import_orders_in_fresh_interpreters():
    orders = [
        ('actions', 'config', 'consistency', 'schema_index', 'trusted_sources', 'providers'),
        ('consistency', 'config', 'actions', 'schema_index', 'providers', 'trusted_sources'),
        ('providers', 'trusted_sources', 'config', 'consistency', 'schema_index', 'actions'),
        ('source_types', 'providers', 'engine', 'consistency', 'config', 'actions'),
    ]
    for order in orders:
        source = 'import importlib\n' + ''.join(
            f'importlib.import_module("backbone_contracts.resolution.{name}")\n'
            for name in order
        )
        result = subprocess.run(
            [sys.executable, '-c', source],
            capture_output=True, text=True, check=False, timeout=20,
        )
        assert result.returncode == 0, result.stderr
