"""Focused offline tests for fixed field-restricted providers and policy intersection."""
from __future__ import annotations
import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4
import pytest

from backbone_contracts.cli import main
from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution import ResolutionEngine
from backbone_contracts.resolution.config import load_policy,load_rules
from backbone_contracts.resolution.trusted_sources import TrustedSources, METHODS
from backbone_contracts.resolution.source_types import SourceUnavailable
from backbone_contracts.storage.identity_registry import IdentifierAllocator
from backbone_contracts.creation import IdentityService
from backbone_contracts.storage.profile_repository import ProfileRepository
from backbone_contracts.storage.registry_paths import RegistryPaths

ROOT=Path(__file__).resolve().parents[1]


def example(name='robot_state.husky_fixed.json'):
    return json.loads((ROOT/'examples'/'robot_states'/name).read_text())


def make_registry(tmp_path, *, robot='husky_01'):
    from backbone_contracts.validation.robot_state_validator import RobotStateProfileContext
    profile = RobotStateProfileContext.load(ROOT/'examples/robot_states/profile_contexts/husky_fixed.profile_context.json')
    repo = ProfileRepository(tmp_path)
    repo.register_revision(profile)
    repo.activate(robot, profile.data['profile_revision'])
    return tmp_path


def test_sources_have_valid_configuration():
    assert METHODS == {'REGISTRY_LOOKUP', 'CONSTANT', 'TEMPLATE', 'FILE_LOOKUP', 'ENUM_DEFAULT'}
    assert TrustedSources().bindings == {
        'ACTIVE_PROFILE_REVISION': ('REGISTRY_LOOKUP', 'profile_revision'),
        'FILE_STATUS_MESSAGE': ('FILE_LOOKUP', 'status_message'),
        'ROBOT_STATUS_NOTE': ('TEMPLATE', 'status_message'),
        'DEFAULT_STATUS_MESSAGE': ('CONSTANT', 'status_message'),
        'UNKNOWN_FAULT_STATUS': ('ENUM_DEFAULT', 'faults.status'),
    }
    assert load_policy('strict').allowed_methods == frozenset()
    assert load_policy('assisted').allowed_methods == frozenset({'REGISTRY_LOOKUP', 'FILE_LOOKUP'})
    assert load_policy('flexible').allowed_methods == METHODS


def test_implemented_provider_methods_match_configuration_schemas():
    """A declared method must have a callable, registered Python provider."""
    from backbone_contracts.resolution.providers import HANDLERS
    from backbone_contracts.schema_registry import SchemaRegistry

    assert METHODS == frozenset(HANDLERS)
    assert all(callable(handler) for handler in HANDLERS.values())

    schemas = SchemaRegistry().schemas
    rule_methods = schemas['resolution_rules.schema.json']["$defs"]["step"]["oneOf"][2]["properties"]["method"]["enum"]
    policy_methods = schemas['resolution_policy.schema.json']["properties"]["allowed_methods"]["items"]["enum"]
    assert set(rule_methods) == METHODS
    assert set(policy_methods) == METHODS


def test_missing_or_invalid_provider_handler_fails_explicitly(monkeypatch):
    from dataclasses import replace
    from types import MappingProxyType
    from backbone_contracts.resolution import providers

    trusted_sources = TrustedSources()
    constant = providers.DEFINITIONS['CONSTANT']
    for replacement in ({}, {'CONSTANT': replace(constant, handler=None)}):
        monkeypatch.setattr(providers, 'DEFINITIONS', MappingProxyType(replacement))
        # The canonical definition owns both the handler and its audit hooks.
        with pytest.raises(ConfigurationError, match='Unimplemented registered method: CONSTANT'):
            trusted_sources.resolve(
                source_id='DEFAULT_STATUS_MESSAGE', method='CONSTANT',
                target_path='status_message', doc={}
            )


def test_profile_revision_is_filled_only_in_assisted_and_flexible(tmp_path):
    root=make_registry(tmp_path)
    doc=example();doc.pop('profile_revision')
    for mode in ('ASSISTED','FLEXIBLE'):
        result=ResolutionEngine(mode, document_type='robot_state').resolve(doc,registry_root=root)
        assert result.snapshot_outcome=='VALID_SNAPSHOT',result.report
        assert result.candidate['profile_revision']=='config_02'
        assert any(a.action=='REGISTRY_LOOKUP' and a.outcome=='APPLIED' for a in result.actions)
    result=ResolutionEngine('STRICT', document_type='robot_state').resolve(doc,registry_root=root)
    assert result.snapshot_outcome=='REJECT_SNAPSHOT'
    assert 'profile_revision' not in result.candidate
    assert any(a.action=='REQUEST_SOURCE' for a in result.actions)
    assert 'profile_revision' not in doc


def test_unavailable_profile_does_not_guess(tmp_path):
    doc=example();doc.pop('profile_revision')
    result=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc,registry_root=tmp_path)
    assert result.snapshot_outcome=='REJECT_SNAPSHOT'
    assert 'profile_revision' not in result.candidate
    assert any(a.outcome=='SOURCE_UNAVAILABLE' for a in result.actions)
    assert any(a.outcome=='REQUIRED_SOURCE' for a in result.actions)


def test_explicit_unknown_revision_is_not_replaced_by_active(tmp_path):
    root=make_registry(tmp_path)
    doc=example();doc['profile_revision']='config_99'
    result=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc,registry_root=root)
    assert result.snapshot_outcome=='REJECT_SNAPSHOT'
    assert result.candidate['profile_revision']=='config_99'
    assert any(f.code=='PROFILE.CONTEXT_UNAVAILABLE' for f in result.report.findings)


def test_profile_repo_exact_and_no_newest_fallback(tmp_path):
    make_registry(tmp_path)
    repo=ProfileRepository(tmp_path)
    assert repo.active('husky_01').data['profile_revision']=='config_02'
    assert repo.revision('husky_01','config_02').data['robot_id']=='husky_01'
    with pytest.raises(FileNotFoundError):repo.revision('husky_01','config_99')
    with pytest.raises(ValueError):repo.active('../evil')


def test_missing_optional_message_is_untouched_by_default():
    doc=example(); doc.pop('status_message')
    for mode in ('STRICT', 'ASSISTED', 'FLEXIBLE'):
        result=ResolutionEngine(mode, document_type='robot_state').resolve(doc)
        assert result.snapshot_outcome == 'VALID_SNAPSHOT'
        assert 'status_message' not in result.candidate
    # Descriptive completion is an explicit opt-in, not an inferred sensor fact.
    assisted=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc, include_optional=True)
    assert 'status_message' not in assisted.candidate
    flexible=ResolutionEngine('FLEXIBLE', document_type='robot_state').resolve(doc, include_optional=True)
    assert flexible.candidate['status_message'].startswith('No additional status information')
    assert any(a.action=='TEMPLATE' and a.outcome=='APPLIED' for a in flexible.actions)


def test_valid_file_lookup_overrides_descriptive_fallback(tmp_path):
    make_registry(tmp_path)
    file=tmp_path / 'registry' / 'resolution_notes' / 'status_message.json'
    file.parent.mkdir(parents=True)
    file.write_text(json.dumps({'status_message':'Approved offline descriptive note'}))
    doc=example();doc.pop('status_message')
    result=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc,registry_root=tmp_path,include_optional=True)
    assert result.snapshot_outcome=='VALID_SNAPSHOT', result.report
    assert result.candidate['status_message']=='Approved offline descriptive note'
    assert any(a.action=='FILE_LOOKUP' and 'sha256=' in a.source and a.outcome=='APPLIED' for a in result.actions)
    assert not any(a.action=='TEMPLATE' and a.outcome=='APPLIED' for a in result.actions)


def test_missing_or_invalid_file_falls_back_without_guessing_health(tmp_path):
    make_registry(tmp_path)
    doc=example();doc.pop('status_message')
    file=tmp_path / 'registry' / 'resolution_notes' / 'status_message.json'
    file.parent.mkdir(parents=True)
    file.write_text('{"status_message":"a", "status_message":"b"}')
    result=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc,registry_root=tmp_path)
    assert result.snapshot_outcome=='VALID_SNAPSHOT'
    assert 'status_message' not in result.candidate
    attempted=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(
        doc,registry_root=tmp_path,include_optional=True)
    assert any(a.action=='FILE_LOOKUP' and a.outcome=='SOURCE_UNAVAILABLE' for a in attempted.actions)
    assert not any(a.action=='TEMPLATE' and a.outcome=='APPLIED' for a in attempted.actions)
    file.unlink()
    file.symlink_to(ROOT/'examples/robot_states/robot_state.husky_fixed.json')
    result=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc,registry_root=tmp_path,include_optional=True)
    assert any(a.action=='FILE_LOOKUP' and a.outcome=='SOURCE_UNAVAILABLE' for a in result.actions)


def test_constant_fallback_and_template_scope(tmp_path):
    provider=TrustedSources()
    # Fixed value is usable for optional descriptive metadata only.
    v=provider.resolve(source_id='DEFAULT_STATUS_MESSAGE', method='CONSTANT',
                       target_path='status_message', doc={})
    assert 'generated note' in v.value
    with pytest.raises(SourceUnavailable):
        provider.resolve(source_id='ROBOT_STATUS_NOTE', method='TEMPLATE',
                         target_path='status_message', doc={'robot_id':'../bad'})
    # Without a valid identity, the resolver tries CONSTANT after TEMPLATE.
    doc=example();doc.pop('robot_id');doc.pop('status_message')
    result=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc)
    assert result.snapshot_outcome=='REJECT_SNAPSHOT'  # required identity missing
    assert 'status_message' not in result.candidate
    flexible=ResolutionEngine('FLEXIBLE', document_type='robot_state').resolve(doc,include_optional=True)
    assert flexible.candidate['status_message']==v.value
    assert any(a.action=='CONSTANT' and a.outcome=='APPLIED' for a in flexible.actions)


def test_explicit_null_or_existing_message_never_overwritten():
    doc=example();doc['status_message']=None
    result=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc)
    assert result.snapshot_outcome=='REJECT_SNAPSHOT'
    assert result.candidate['status_message'] is None
    doc['status_message']='Operator provided message'
    result=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc)
    assert result.snapshot_outcome=='VALID_SNAPSHOT'
    assert result.candidate['status_message']=='Operator provided message'
    assert not any(a.path=='status_message' for a in result.actions)


def test_fixed_trusted_source_rejects_unauthorized_combinations(tmp_path):
    provider=TrustedSources()
    for method, source_id, target in (
        ('CONSTANT', 'DEFAULT_STATUS_MESSAGE', 'subsystems.mobile_base.velocity'),
        ('TEMPLATE', 'ROBOT_STATUS_NOTE', 'robot_id'),
        ('FILE_LOOKUP', 'FILE_STATUS_MESSAGE', 'profile_revision'),
        ('ENUM_DEFAULT', 'UNKNOWN_FAULT_STATUS', 'power.status'),
        ('REGISTRY_LOOKUP', 'ACTIVE_PROFILE_REVISION', 'robot_id'),
        ('REGISTRY_LOOKUP', 'NOT_REGISTERED', 'profile_revision'),
        ('UUID4', 'NEW_RECORD_ID', 'robot_id'),
    ):
        with pytest.raises(ConfigurationError):
            provider.resolve(source_id=source_id, method=method, target_path=target,
                             doc={'robot_id':'husky_01'}, registry_root=tmp_path)
    with pytest.raises(SourceUnavailable):
        provider.resolve(source_id='ACTIVE_PROFILE_REVISION',method='REGISTRY_LOOKUP',
                         target_path='profile_revision',doc={'robot_id':'husky_01'})


def test_enum_default_unknown_and_mark_unknown_fallback():
    doc=example();doc['faults']={}
    result=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc)
    assert result.snapshot_outcome=='REJECT_SNAPSHOT'
    assert result.candidate['faults']=={}
    assert any(a.action=='ENUM_DEFAULT' and a.outcome=='NOT_PERMITTED' for a in result.actions)
    flexible=ResolutionEngine('FLEXIBLE', document_type='robot_state').resolve(doc)
    assert flexible.snapshot_outcome=='VALID_SNAPSHOT'
    assert flexible.candidate['faults']=={'status':'UNKNOWN'}
    assert any(a.action=='ENUM_DEFAULT' and a.outcome=='APPLIED' for a in flexible.actions)
    # An ASSISTED custom policy cannot regain MARK_UNKNOWN.
    from dataclasses import replace
    from backbone_contracts.resolution.config import ResolutionPolicy
    assisted=load_policy('assisted')
    limited=replace(assisted,allowed_methods=frozenset())
    result=ResolutionEngine('ASSISTED',policy=limited, document_type='robot_state').resolve(doc)
    assert result.snapshot_outcome=='REJECT_SNAPSHOT'
    assert any(a.action=='MARK_UNKNOWN' and a.outcome=='NOT_PERMITTED' for a in result.actions)
    strict=ResolutionEngine('STRICT', document_type='robot_state').resolve(doc)
    assert strict.snapshot_outcome=='REJECT_SNAPSHOT'
    assert 'status' not in strict.candidate['faults']


def test_registered_rule_methods_are_permitted_only_on_designated_fields(tmp_path):
    prefix='version: 2\ndocument_type: robot_state\nschema_name: robot_state.schema.json\nrules:\n'
    from backbone_contracts.resolution.config import load_rules
    file=tmp_path/'method.yaml'
    valid=(
        ('status_message','FILE_LOOKUP','FILE_STATUS_MESSAGE'),
        ('status_message','CONSTANT','DEFAULT_STATUS_MESSAGE'),
        ('status_message','TEMPLATE','ROBOT_STATUS_NOTE'),
        ('faults.status','ENUM_DEFAULT','UNKNOWN_FAULT_STATUS'),
    )
    for path,method,source in valid:
        file.write_text(prefix+f'  {path}:\n    on_missing: [{{method: {method}, source: {source}}}]\n')
        assert load_rules(file).rules[path]['on_missing'][0]['method']==method
    invalid=(
        ('robot_id','REGISTRY_LOOKUP','ACTIVE_PROFILE_REVISION'),
        ('profile_revision','REGISTRY_LOOKUP','NOT_REGISTERED'),
        ('subsystems.mobile_base.velocity','FILE_LOOKUP','FILE_STATUS_MESSAGE'),
        ('power.status','ENUM_DEFAULT','UNKNOWN_FAULT_STATUS'),
    )
    for path,method,source in invalid:
        file.write_text(prefix+f'  {path}:\n    on_missing: [{{method: {method}, source: {source}}}]\n')
        with pytest.raises(ConfigurationError):load_rules(file)


def test_velocity_and_physical_state_not_invented():
    doc=example();doc['subsystems']['mobile_base'].pop('velocity')
    for mode in ('STRICT','ASSISTED','FLEXIBLE'):
        result=ResolutionEngine(mode, document_type='robot_state').resolve(doc)
        assert result.snapshot_outcome=='VALID_SNAPSHOT'
        assert 'velocity' not in result.candidate['subsystems']['mobile_base']
        assert any(f.code == 'STATE.STOPPED_UNVERIFIED' for f in result.report.findings)


def test_robot_state_rules_cannot_use_uuid_or_constant_for_velocity(tmp_path):
    rules=tmp_path/'rules.yaml'
    prefix='version: 2\ndocument_type: robot_state\nschema_name: robot_state.schema.json\nrules:\n'
    rules.write_text(prefix+'  robot_id:\n    on_missing: [{method: UUID4, source: NEW_RECORD_ID}]\n')
    with pytest.raises(ConfigurationError):load_rules(rules)
    rules.write_text(prefix+'  subsystems.mobile_base.velocity:\n    on_missing: [{method: CONSTANT, source: DEFAULT_STATUS_MESSAGE}]\n')
    with pytest.raises(ConfigurationError):load_rules(rules)


def test_creation_service_allocates_uniquely_and_claims_on_disk(tmp_path):
    service=IdentityService(tmp_path)
    one=service.allocate_new('execution')
    two=service.allocate_new('execution')
    assert one!=two
    directory=RegistryPaths(tmp_path).allocated_ids('execution')
    for ident in (one,two):
        assert json.loads((directory/f'{ident}.json').read_text())['id']==ident
    with pytest.raises(ValueError): service.allocate_new('robot')


def test_uuid4_collision_race_exclusive_creation(tmp_path):
    original=uuid4();new=uuid4()
    existing=RegistryPaths(tmp_path).allocated_ids('command')
    existing.mkdir(parents=True)
    (existing/f'{original}.json').write_text('{}')
    values=iter([original,new])
    result=IdentifierAllocator(tmp_path,uuid_factory=lambda:next(values)).create('command',max_attempts=2)
    assert result==str(new)
    assert json.loads((existing/f'{new}.json').read_text())['id']==str(new)
    with pytest.raises(RuntimeError):
        IdentifierAllocator(tmp_path,uuid_factory=lambda:original).create('command',max_attempts=1)


def test_cli_registered_profile_lookup_and_explicit_creation(tmp_path,capsys):
    make_registry(tmp_path)
    doc=example();doc.pop('profile_revision')
    file=tmp_path/'candidate.json';file.write_text(json.dumps(doc))
    assert main(['resolve', 'robot_state',str(file),'--mode','ASSISTED','--registry-root',str(tmp_path)])==0
    payload=json.loads(capsys.readouterr().out)
    assert payload['candidate']['profile_revision']=='config_02'
    assert main(['new-id','execution','--registry-root',str(tmp_path)])==0
    identifier=capsys.readouterr().out.strip()
    assert (RegistryPaths(tmp_path).allocated_ids('execution')/f'{identifier}.json').is_file()
    assert main(['validate', 'robot_state',str(ROOT/'examples/robot_states/robot_state.husky_fixed.json'),
                 '--registry-root',str(tmp_path)])==0
    assert 'VALID_SNAPSHOT' in capsys.readouterr().out


def test_registered_runtime_store_persists_only_valid_snapshots(tmp_path):
    from backbone_contracts import RobotState
    from backbone_contracts.state.service import RobotStateService
    from backbone_contracts.errors import SnapshotConflictError
    make_registry(tmp_path)
    service=RobotStateService.for_registered_robot(tmp_path,'husky_01')
    doc=example()
    state=RobotState.from_dict(doc)
    service.accept(state)
    persisted=RegistryPaths(tmp_path).latest_robot_state('husky_01')
    assert persisted.is_file()
    assert service.current().robot_id=='husky_01'
    with pytest.raises(SnapshotConflictError):service.accept(state)
    wrong=deepcopy(doc)
    wrong['profile_revision']='config_99'
    with pytest.raises(FileNotFoundError):service.accept(RobotState.from_dict(wrong))
    assert json.loads(persisted.read_text())['profile_revision']=='config_02'


def test_source_lookup_requires_exact_robot_identity(tmp_path):
    make_registry(tmp_path)
    doc=example();doc.pop('profile_revision');doc['robot_id']='some_other_robot'
    result=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc,registry_root=tmp_path)
    assert result.snapshot_outcome=='REJECT_SNAPSHOT'
    assert 'profile_revision' not in result.candidate


def test_explicit_context_cannot_override_registered_exact_revision(tmp_path):
    from backbone_contracts.validation.robot_state_validator import StateContext,RobotStateProfileContext
    make_registry(tmp_path)
    mismatched=json.loads((ROOT/'examples/robot_states/profile_contexts/husky_swappable.profile_context.json').read_text())
    # Same robot/revision, but different configured mounts/subsystems.
    context=StateContext(profile=RobotStateProfileContext.from_dict(mismatched))
    result=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(example(),context=context,registry_root=tmp_path)
    assert result.snapshot_outcome=='REJECT_SNAPSHOT'
    assert any(f.code=='PROFILE.CONTEXT_UNAVAILABLE' for f in result.report.findings)
