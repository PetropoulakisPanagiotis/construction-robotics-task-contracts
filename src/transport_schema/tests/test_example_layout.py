"""Keep illustrative examples separate from the core implementation."""
from __future__ import annotations

import json
from importlib import resources
from pathlib import Path

from backbone_contracts.cli import main
from backbone_contracts.cli_contracts.examples import example_catalog, example_document
from backbone_contracts.models.schema_contract import SchemaBindingValidator
from backbone_contracts.storage.contract_catalog import CONTRACT_TYPES


ROOT = Path(__file__).resolve().parents[1]


def test_examples_are_not_embedded_in_core_package():
    assert not (ROOT / 'backbone_contracts/example_data').exists()
    assert resources.files('examples').joinpath('catalog.json').is_file()


def test_all_catalog_entries_resolve_into_top_level_examples():
    catalog = example_catalog()
    assert len(catalog) >= 19
    for name, entry in catalog.items():
        path = ROOT / 'examples' / entry['path']
        assert path.is_file(), name
        assert path.resolve().is_relative_to((ROOT / 'examples').resolve())
        document, metadata = example_document(name)
        assert metadata == entry
        schema = ('robot_state.schema.json' if entry['family'] == 'robot_state'
                  else CONTRACT_TYPES[entry['family']][0].schema_name)
        assert SchemaBindingValidator(schema).check(document).valid, name


def test_robot_state_examples_use_domain_directory():
    catalog = example_catalog()
    assert catalog['husky_fixed_state']['path'] == 'robot_states/robot_state.husky_fixed.json'
    assert (ROOT / 'examples/robot_states/robot_state.husky_fixed.json').is_file()
    assert not list((ROOT / 'examples').glob('robot_state.*.json'))
    assert not (ROOT / 'examples/profile_contexts').exists()
    assert not (ROOT / 'examples/candidates').exists()
    assert not (ROOT / 'examples/invalid').exists()
    assert (ROOT / 'examples/robot_states/robot_state.husky_swappable.json').is_file()
    assert (ROOT / 'examples/robot_states/profile_contexts/husky_fixed.profile_context.json').is_file()
    assert (ROOT / 'examples/robot_states/invalid/robot_state.attached_no_id.json').is_file()


def test_cli_examples_init_uses_top_level_examples(tmp_path):
    output = tmp_path / 'draft.json'
    assert main(['init', 'robot_profile', str(output),
                 '--example', 'husky_base_01_profile']) == 0
    assert json.loads(output.read_text()) == json.loads(
        (ROOT / 'examples/robot_profiles/husky_base_01_profile.json').read_text())
