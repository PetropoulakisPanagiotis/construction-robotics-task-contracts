"""Contract-grouped YAML rules must still agree with canonical schema definitions."""
from importlib import resources
from pathlib import Path
import json
import pytest
from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution.config import load_all_rules, load_rules
from backbone_contracts.resolution.contracts.robot_state import ROBOT_STATE
from backbone_contracts.resolution import ResolutionEngine

ROOT = Path(__file__).resolve().parents[1]
MODULES = ROBOT_STATE.rule_modules


def test_only_one_robot_state_ruleset_and_expected_modules():
    assert MODULES == (
        'robot_state/common', 'robot_state/attachments',
        'robot_state/mobile_base', 'robot_state/manipulators',
        'robot_state/grippers', 'robot_state/power', 'robot_state/faults',
    )
    names = [p.name for p in (ROOT/'resolution'/'contracts'/'robot_state'/'rules').glob('*.yaml')]
    assert sorted(names) == sorted(Path(m).name+'.yaml' for m in MODULES)
    assert not list((ROOT/'resolution'/'contracts').glob('*.yaml'))


def test_nested_rules_can_load_from_packaged_resources_and_explicit_files():
    combined = load_all_rules()
    from_modules = {}
    for module in MODULES:
        via_package = load_rules(module).rules
        via_suffix = load_rules(module + '.yaml').rules
        via_file = load_rules(ROOT/'resolution'/'contracts'/module.split('/')[0]/'rules'/f"{module.split('/')[1]}.yaml").rules
        assert via_package == via_suffix == via_file
        assert set(from_modules).isdisjoint(via_package)
        from_modules.update(via_package)
    assert combined.rules == from_modules
    assert set(combined.rules) <= ROBOT_STATE.allowed_paths
    assert load_all_rules('robot_state').rules == combined.rules
    assert all(x in combined.rules for x in ('profile_revision', 'power.status', 'attachments'))


def test_invalid_document_families_or_old_names_not_silently_accepted():
    with pytest.raises(ConfigurationError):
        load_all_rules('navigation_task')
    with pytest.raises(FileNotFoundError):
        load_rules('robot_state')
    with pytest.raises(FileNotFoundError):
        load_rules('robot_state/../secrets')


def test_packaged_rule_resources_and_canonical_schema_available():
    root = resources.files('resolution').joinpath('contracts', 'robot_state', 'rules')
    for module in MODULES:
        assert root.joinpath(Path(module).name + '.yaml').is_file()
    schema = json.loads(resources.files('schema').joinpath(
        'robot_state','robot_state.schema.json').read_text())
    assert schema['$id'] == 'robot_state/robot_state.schema.json'
    assert schema['properties']['power']['$ref'] == 'power.schema.json'
    assert schema['properties']['attachments']['items']['$ref'] == 'attachments/attachment.schema.json'


def test_rule_modules_keep_schema_enforcement_for_invalid_example():
    doc = json.loads((ROOT/'examples'/'robot_states'/'robot_state.fixed_arm.json').read_text())
    doc['subsystems']['manipulators'][0]['joint_data_status'] = 'KNOWN'
    doc['subsystems']['manipulators'][0].pop('joint_state_status', None)
    result = ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc)
    assert result.snapshot_outcome == 'REJECT_SNAPSHOT'


def test_every_configured_rule_path_exists_in_canonical_schema():
    """Field rules and conditional guards must navigate actual typed schema props."""
    import urllib.parse

    schema_dir = ROOT / 'schema' / 'robot_state'
    schema_root = schema_dir / 'robot_state.schema.json'

    def child_schema(schema, file, field):
        # Resolve all local references, without network lookups.
        while '$ref' in schema:
            ref, _, fragment = schema['$ref'].partition('#')
            if ref:
                target = (file.parent / urllib.parse.unquote(ref)).resolve()
                assert target.is_relative_to((ROOT / 'schema').resolve()), target
                file = target
                schema = json.loads(file.read_text())
            if fragment:
                for key in fragment.removeprefix('/').split('/'):
                    schema = schema[key.replace('~1', '/').replace('~0', '~')]
        if schema.get('type') == 'array':
            return child_schema(schema['items'], file, field)
        return schema['properties'][field], file

    def path_exists(path):
        current = json.loads(schema_root.read_text())
        current_file = schema_root
        try:
            for part in path.split('.'):
                current, current_file = child_schema(current, current_file, part)
            return True
        except (KeyError, TypeError):
            return False

    for path, rule in load_all_rules().rules.items():
        assert path_exists(path), f'Missing schema property for rule: {path}'
        if 'when_present' in rule:
            assert path_exists(rule['when_present'])
        if 'when' in rule:
            assert path_exists(rule['when']['path'])
