"""Two-level policy selection: exact-path, both directions, no schema weakening."""
from __future__ import annotations
from copy import deepcopy
import json
from pathlib import Path
import pytest

from backbone_contracts.errors import ConfigurationError
from backbone_contracts.cli import main
from backbone_contracts.resolution import (
    ResolutionEngine, PolicySelection, load_policy_selection,
    validate_policy_selection,
)
from backbone_contracts.resolution.consistency import ResolutionConsistencyChecker
from backbone_contracts.schema_registry import SchemaRegistry

ROOT=Path(__file__).resolve().parents[1]
EXAMPLE=ROOT/'examples'/'robot_states'/'robot_state.husky_fixed.json'


def state():
    return json.loads(EXAMPLE.read_text())


def test_packaged_two_level_policy_schema_and_example():
    registry=SchemaRegistry()
    assert 'resolution_policy_selection.schema.json' in registry.schemas
    s=load_policy_selection('robot_state')
    assert s.default_mode=='STRICT'
    assert s.effective_mode('status_message')=='ASSISTED'
    assert s.effective_mode('profile_revision')=='STRICT'
    assert s.policy_origin('status_message')=='PROPERTY_OVERRIDE'
    assert s.policy_origin('profile_revision')=='GLOBAL_DEFAULT'
    assert not ResolutionConsistencyChecker().check(policy_selection=s).errors


def test_looser_override_under_global_strict_can_fill_approved_metadata():
    doc=state(); doc.pop('status_message')
    baseline=ResolutionEngine('STRICT', document_type='robot_state').resolve(doc)
    assert 'status_message' not in baseline.candidate
    s=PolicySelection('STRICT', {'status_message':'FLEXIBLE'}, document_type='robot_state')
    result=ResolutionEngine(policy_selection=s, document_type='robot_state').resolve(doc,include_optional=True)
    assert result.snapshot_outcome=='VALID_SNAPSHOT'
    assert result.candidate['status_message'].startswith('No additional status information')
    applied=[a for a in result.actions if a.path=='status_message' and a.outcome=='APPLIED']
    assert len(applied)==1
    assert applied[0].policy_mode=='FLEXIBLE'
    assert applied[0].policy_origin=='PROPERTY_OVERRIDE'
    assert result.to_dict()['policy_selection']['default']=='STRICT'
    assert 'status_message' not in doc


def test_stricter_override_under_global_assisted_prevents_fill():
    doc=state();doc.pop('status_message')
    s=PolicySelection('ASSISTED', {'status_message':'STRICT'}, document_type='robot_state')
    result=ResolutionEngine(policy_selection=s, document_type='robot_state').resolve(doc)
    assert result.snapshot_outcome=='VALID_SNAPSHOT'  # optional missing message
    assert 'status_message' not in result.candidate
    assert not [a for a in result.actions if a.path=='status_message']  # Optional field skipped.


def test_missing_required_motion_status_obeys_override_both_directions():
    doc=state();doc['subsystems']['mobile_base'].pop('motion_state')
    assisted=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc)
    assert 'motion_state' not in assisted.candidate['subsystems']['mobile_base']
    assert assisted.snapshot_outcome=='REJECT_SNAPSHOT'
    strict_override=ResolutionEngine(policy_selection=PolicySelection('ASSISTED', {
        'subsystems.mobile_base.motion_state':'STRICT'}, document_type='robot_state'), document_type='robot_state').resolve(doc)
    assert 'motion_state' not in strict_override.candidate['subsystems']['mobile_base']
    assert any(a.action=='REQUEST_SOURCE' and a.policy_mode=='STRICT' for a in strict_override.actions)
    assert strict_override.snapshot_outcome=='REJECT_SNAPSHOT'
    looser=ResolutionEngine(policy_selection=PolicySelection('STRICT', {
        'subsystems.mobile_base.motion_state':'FLEXIBLE'}, document_type='robot_state'), document_type='robot_state').resolve(doc)
    assert looser.candidate['subsystems']['mobile_base']['motion_state']=='UNKNOWN'
    assert looser.snapshot_outcome=='VALID_SNAPSHOT'


def test_global_default_applies_to_unoverridden_rules():
    doc=state();doc.pop('profile_revision');doc.pop('status_message')
    s=PolicySelection('STRICT', {'status_message':'ASSISTED'}, document_type='robot_state')
    result=ResolutionEngine(policy_selection=s, document_type='robot_state').resolve(doc)
    assert result.snapshot_outcome=='REJECT_SNAPSHOT'
    assert 'profile_revision' not in result.candidate
    assert any(a.path=='profile_revision' and a.policy_origin=='GLOBAL_DEFAULT'
               and a.policy_mode=='STRICT' for a in result.actions)
    assert 'status_message' not in result.candidate


def test_existing_source_rules_cannot_be_replaced_by_override():
    doc=state();doc['subsystems']['mobile_base']['velocity'].pop('observed_at')
    s=PolicySelection('FLEXIBLE', {'subsystems.mobile_base.velocity.observed_at':'FLEXIBLE'}, document_type='robot_state')
    result=ResolutionEngine(policy_selection=s, document_type='robot_state').resolve(doc)
    assert 'observed_at' not in result.candidate['subsystems']['mobile_base']['velocity']
    assert any(a.action=='REQUEST_SOURCE' for a in result.actions)
    assert result.snapshot_outcome=='REJECT_SNAPSHOT'
    # An override cannot relax schema constraints or permit fake physical observations.


def test_no_rule_override_is_reported_in_audit_and_is_not_implicitly_recursive():
    doc=state()
    doc['subsystems']['mobile_base']['velocity'].pop('observed_at')
    s=PolicySelection('STRICT', {'subsystems.mobile_base.velocity':'ASSISTED'}, document_type='robot_state')
    result=ResolutionEngine(policy_selection=s, document_type='robot_state').resolve(doc)
    consistency=ResolutionConsistencyChecker().check(policy_selection=s)
    assert any(w.code=='POLICY_SELECTION.NO_RULE' for w in consistency.warnings)
    assert any(d.path=='subsystems.mobile_base.velocity' and not d.rule_present
               and d.origin=='PROPERTY_OVERRIDE_UNUSED_NO_RULE' for d in result.policy_decisions)
    assert any(a.path=='subsystems.mobile_base.velocity.observed_at'
               and a.policy_mode=='STRICT' for a in result.actions)
    assert result.snapshot_outcome=='REJECT_SNAPSHOT'


@pytest.mark.parametrize('path',[
    'does_not_exist', 'subsystems.mobile_base.fake_field',
    'subsystems.manipulators.motion_state',  # inside an array: unsupported
    'subsystems.manipulators[].motion_state',
    'subsystems.mobile_base.*',
    'subsystems.mobile_base.velocity[0]',
    'subsystems.mobile_base.motion_state.extra',
])
def test_invalid_or_unsupported_override_paths_are_rejected(path):
    with pytest.raises(ConfigurationError):
        ResolutionEngine(policy_selection=PolicySelection('ASSISTED', {path:'STRICT'}, document_type='robot_state'), document_type='robot_state')


@pytest.mark.parametrize('config',[
    {'default_mode':'INVALID','overrides':{}},
    {'default_mode':'ASSISTED','overrides':{'status_message':'AUTO'}},
    {'default_mode':'ASSISTED','overrides':{'status_message':None}},
    {'default_mode':'ASSISTED','overrides':{'status_message':['STRICT']}},
    {'default_mode':['STRICT'],'overrides':{}},
])
def test_unknown_mode_is_rejected(config):
    with pytest.raises(ConfigurationError): PolicySelection(**config, document_type='robot_state')


def test_selection_mapping_is_defensively_immutable():
    overrides={'status_message':'STRICT'}
    selection=PolicySelection('ASSISTED',overrides, document_type='robot_state')
    overrides['status_message']='FLEXIBLE'
    assert selection.effective_mode('status_message')=='STRICT'
    with pytest.raises(TypeError): selection.overrides['status_message']='FLEXIBLE'


def test_mode_and_selection_conflict_is_rejected():
    with pytest.raises(ConfigurationError,match='conflicts'):
        ResolutionEngine('FLEXIBLE',policy_selection=PolicySelection('STRICT', document_type='robot_state'), document_type='robot_state')


def write(tmp_path,text):
    p=tmp_path/'selection.yaml';p.write_text(text);return p


def test_selection_yaml_invalid_key_and_duplicate_rejected(tmp_path):
    template='version: 1\ndocument_type: robot_state\nresolution_policy:\n  default: STRICT\n  overrides:\n    status_message: ASSISTED\n'
    with pytest.raises(ConfigurationError, match='Duplicate'):
        load_policy_selection(write(tmp_path,template+'    status_message: STRICT\n'))
    with pytest.raises(ConfigurationError):
        load_policy_selection(write(tmp_path,template+'unexpected: true\n'))
    with pytest.raises(ConfigurationError):
        load_policy_selection(write(tmp_path,template.replace('robot_state','transport_task')))
    with pytest.raises(ConfigurationError):
        load_policy_selection(write(tmp_path,template.replace('status_message','no_such_property')))
    with pytest.raises(ConfigurationError):
        load_policy_selection(write(tmp_path,template.replace('ASSISTED','DANGEROUS')))


def test_custom_schema_registry_rejects_stale_override_after_schema_change():
    selection=PolicySelection('ASSISTED', {'status_message':'STRICT'}, document_type='robot_state')
    schemas=SchemaRegistry()
    schemas.schemas=deepcopy(schemas.schemas)
    schemas.schemas['robot_state.schema.json']['properties'].pop('status_message')
    with pytest.raises(ConfigurationError):
        validate_policy_selection(selection,schemas=schemas)
    report=ResolutionConsistencyChecker(schemas=schemas).check(policy_selection=selection)
    assert any(e.code=='POLICY_SELECTION.INVALID' for e in report.errors)


def test_cli_policy_selection_runs_and_reports_effective_modes(tmp_path, capsys):
    candidate=state();candidate.pop('status_message')
    src=tmp_path/'candidate.json';src.write_text(json.dumps(candidate))
    selection=write(tmp_path,'version: 1\ndocument_type: robot_state\nresolution_policy:\n  default: STRICT\n  overrides:\n    status_message: ASSISTED\n')
    assert main(['resolve', 'robot_state',str(src),'--policy-selection',str(selection)])==0
    result=json.loads(capsys.readouterr().out)
    assert result['policy_selection']['default']=='STRICT'
    assert 'status_message' not in result['candidate']
    assert not any(a['path']=='status_message' for a in result['actions'])
    assert main(['resolve', 'robot_state',str(src),'--mode','FLEXIBLE','--policy-selection',str(selection)])==2
    assert 'conflicts' in capsys.readouterr().err


def test_original_global_mode_api_unchanged_and_no_automatic_selection():
    doc=state();doc.pop('status_message')
    assert ResolutionEngine( document_type='robot_state').policy.mode=='ASSISTED'
    assert 'status_message' not in ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc).candidate
    assert 'status_message' not in ResolutionEngine('STRICT', document_type='robot_state').resolve(doc).candidate
