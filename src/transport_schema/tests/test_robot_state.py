"""Offline unit and CLI tests for robot-state v2.5 and dynamic attachment semantics."""
from __future__ import annotations
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import subprocess
import sys
from pathlib import Path

import pytest

from backbone_contracts import (
    ContractValidationError, RobotState, RobotStateValidator,
    RobotStateProfileContext, StateContext, SchemaRegistry,
    JsonStore, SnapshotConflictError, decide_snapshot,
)
from backbone_contracts.cli import main
from backbone_contracts.resolution import ResolutionEngine
from backbone_contracts.resolution.config import load_all_rules, load_policy, load_rules
from backbone_contracts.errors import ConfigurationError

BASE = Path(__file__).resolve().parents[1]
EX = BASE / 'examples' / 'robot_states'


def read(name):
    return json.loads((EX / name).read_text())


def context(name):
    return StateContext(profile=RobotStateProfileContext.load(
        EX / 'profile_contexts' / (name + '.profile_context.json')))


@pytest.mark.parametrize('filename,profile', [
    ('robot_state.husky_fixed.json', 'husky_fixed'),
    ('robot_state.husky_swappable.json', 'husky_swappable'),
    ('robot_state.fixed_arm.json', 'fixed_arm'),
    ('robot_state.tool_gripper.json', 'tool_changer'),
    ('robot_state.tool_camera.json', 'tool_changer'),
    ('robot_state.tool_empty.json', 'tool_changer'),
    ('robot_state.tool_unknown.json', 'tool_changer'),
])
def test_valid_examples(filename, profile):
    result = RobotStateValidator().check(read(filename), context=context(profile))
    assert result.valid, str(result)
    assert decide_snapshot(result) == 'VALID_SNAPSHOT'


def test_all_local_schemas_load():
    r = SchemaRegistry()
    assert 'attachment.schema.json' in r.schemas
    assert 'robot_state_profile_context.schema.json' in r.schemas
    assert r.schemas['robot_state.schema.json']['properties']['schema_version']['const'] == '2.12'
    assert 'active_carrier_id' not in r.schemas['robot_state.schema.json']['properties']


def test_profile_context_is_explicit_offline_projection():
    p = context('husky_fixed').profile
    assert p.data['dynamic_mounts'] == []
    assert p.data['subsystems']['mobile_base'] is True


def test_fixed_husky_needs_no_attachments():
    doc = read('robot_state.husky_fixed.json')
    assert 'attachments' not in doc
    assert RobotStateValidator().check(doc, context=context('husky_fixed')).valid


def test_unreported_dynamic_mount_fails_context():
    doc = read('robot_state.husky_swappable.json')
    doc.pop('attachments')
    rep = RobotStateValidator().check(doc, context=context('husky_swappable'))
    assert not rep.valid
    assert 'STATE.ATTACHMENT_MOUNT_SET' in [i.code for i in rep.findings]


def test_permanent_robot_cannot_report_dynamic_mount():
    doc = read('robot_state.husky_fixed.json')
    doc['attachments'] = [{'mount_id':'base_platform','status':'EMPTY', 'observed_at': '2026-10-19T12:00:00Z'}]
    assert not RobotStateValidator().check(doc, context=context('husky_fixed')).valid


@pytest.mark.parametrize('status, idval,ok', [
    ('ATTACHED', 'bucket_carrier_01', True),
    ('ATTACHED', None, False),
    ('EMPTY', None, True),
    ('EMPTY', 'bucket_carrier_01', False),
    ('UNKNOWN', None, True),
    ('UNKNOWN', 'bucket_carrier_01', False),
    ('WRONG', None, False),
])
def test_attachment_status_conditions(status,idval,ok):
    doc=read('robot_state.husky_swappable.json')
    att={'mount_id':'base_platform','status':status}
    if status in ('ATTACHED', 'EMPTY'):
        att['observed_at'] = doc['timestamp']
    if idval is not None: att['attachment_id']=idval
    doc['attachments']=[att]
    rep=RobotStateValidator().check(doc, context=context('husky_swappable'))
    assert rep.valid == ok, str(rep)


def test_unknown_attachment_is_not_empty():
    rep=RobotStateValidator().check(read('robot_state.tool_unknown.json'),context=context('tool_changer'))
    assert rep.valid and rep.decision=='REVIEW_REQUIRED'
    assert 'STATE.ATTACHMENT_UNKNOWN' in [f.code for f in rep.findings]


@pytest.mark.parametrize('bad', ['invented_carrier_99', 'parallel_gripper_01'])
def test_unregistered_attachment_rejected(bad):
    doc=read('robot_state.husky_swappable.json')
    doc['attachments'][0]['attachment_id']=bad
    rep=RobotStateValidator().check(doc,context=context('husky_swappable'))
    assert not rep.valid and any(f.code=='STATE.ATTACHMENT_NOT_ALLOWED' for f in rep.findings)


def test_unknown_mount_rejected():
    doc=read('robot_state.husky_swappable.json')
    doc['attachments'][0]['mount_id']='unknown_mount'
    assert not RobotStateValidator().check(doc,context=context('husky_swappable')).valid


def test_duplicate_mount_report_rejected():
    doc=read('robot_state.husky_swappable.json')
    doc['attachments'].append(deepcopy(doc['attachments'][0]))
    rep=RobotStateValidator().check(doc,context=context('husky_swappable'))
    assert any(f.code=='STATE.DUPLICATE_MOUNT' for f in rep.findings)


def test_duplicate_equipment_at_two_mounts_rejected():
    ctx=context('tool_changer')
    data=deepcopy(ctx.profile.data)
    data['dynamic_mounts'].append({'mount_id':'second_flange','allowed_attachments':[{'attachment_id':'parallel_gripper_01','gripper_id':'tool_gripper_01'}]})
    # Can be compatible with multiple mounts, but physically mounted on only one.
    profile=RobotStateProfileContext.from_dict(data)
    doc=read('robot_state.tool_gripper.json')
    doc['attachments'].append({'mount_id':'second_flange','status':'ATTACHED','attachment_id':'parallel_gripper_01','observed_at':doc['timestamp']})
    rep=RobotStateValidator().check(doc, context=StateContext(profile=profile))
    assert any(f.code=='STATE.DUPLICATE_ATTACHED_EQUIPMENT' for f in rep.findings)


def test_tool_change_requires_gripper_state():
    doc=read('robot_state.tool_gripper.json')
    doc['subsystems'].pop('grippers')
    rep=RobotStateValidator().check(doc,context=context('tool_changer'))
    assert any(f.code=='STATE.GRIPPER_APPLICABILITY' for f in rep.findings)


def test_camera_tool_does_not_require_gripper():
    doc=read('robot_state.tool_camera.json')
    assert 'grippers' not in doc['subsystems']
    assert RobotStateValidator().check(doc,context=context('tool_changer')).valid


def test_camera_tool_rejects_leftover_gripper_state():
    doc=read('robot_state.tool_camera.json')
    doc['subsystems']['grippers']=read('robot_state.tool_gripper.json')['subsystems']['grippers']
    assert any(f.code=='STATE.GRIPPER_APPLICABILITY' for f in RobotStateValidator().check(doc,context=context('tool_changer')).findings)


def test_fixed_gripper_present_without_attachment_report():
    doc=read('robot_state.fixed_arm.json')
    assert doc['subsystems']['grippers'][0]['gripper_id']=='fixed_gripper_01'
    assert 'attachments' not in doc


def test_incompatible_profile_revision_rejected():
    doc=read('robot_state.husky_fixed.json')
    doc['profile_revision']='config_77'
    assert not RobotStateValidator().check(doc,context=context('husky_fixed')).valid


def test_reject_unsupported_active_carrier_id():
    doc=read('robot_state.husky_fixed.json')
    doc['active_carrier_id']='tray_01'
    assert not RobotStateValidator().check(doc).valid


def test_reject_unsupported_schema_version():
    doc=read('robot_state.husky_fixed.json')
    doc['schema_version']='2.0'
    assert not RobotStateValidator().check(doc).valid


def test_unknown_payload_field_forbidden():
    doc=read('robot_state.husky_fixed.json')
    doc['payload_id']='toolbox_01'
    assert not RobotStateValidator().check(doc).valid


def test_profile_requires_dynamic_mounts_in_new_adapter():
    p=deepcopy(context('husky_fixed').profile.data)
    p.pop('dynamic_mounts')
    with pytest.raises(ContractValidationError): RobotStateProfileContext.from_dict(p)


def test_profile_reject_duplicate_dynamic_mounts():
    p=deepcopy(context('tool_changer').profile.data)
    p['dynamic_mounts'].append(deepcopy(p['dynamic_mounts'][0]))
    with pytest.raises(ContractValidationError,match='PROFILE.DUPLICATE_MOUNT'):
        RobotStateProfileContext.from_dict(p)


def test_profile_reject_duplicate_allowed_attachments():
    p=deepcopy(context('tool_changer').profile.data)
    p['dynamic_mounts'][0]['allowed_attachments'].append(deepcopy(p['dynamic_mounts'][0]['allowed_attachments'][0]))
    with pytest.raises(ContractValidationError,match='PROFILE.DUPLICATE_ATTACHMENT'):
        RobotStateProfileContext.from_dict(p)


def test_profile_reject_ambiguous_gripper_identity():
    p=deepcopy(context('tool_changer').profile.data)
    p['dynamic_mounts'].append({'mount_id':'second','allowed_attachments':[{'attachment_id':'parallel_gripper_01','gripper_id':'other_gripper'}]})
    with pytest.raises(ContractValidationError,match='PROFILE.AMBIGUOUS_ATTACHMENT'):
        RobotStateProfileContext.from_dict(p)


def test_attachment_observation_in_future_rejected():
    doc=read('robot_state.husky_swappable.json')
    doc['attachments'][0]['observed_at']='2026-10-19T12:01:00Z'
    rep=RobotStateValidator().check(doc,context=context('husky_swappable'))
    assert not rep.valid
    assert any(f.code=='STATE.OBSERVATION_AFTER_SNAPSHOT' for f in rep.findings)


def test_attachment_stale_observation_rejected_when_requested():
    doc=read('robot_state.husky_swappable.json')
    at=datetime(2026,10,19,12,0,10,tzinfo=timezone.utc)
    ctx=StateContext(profile=context('husky_swappable').profile,now=at, require_fresh_observations=True,max_observation_age_s=5.0)
    rep=RobotStateValidator().check(doc,context=ctx)
    assert any(f.code=='STATE.STALE_OBSERVATION' and f.path.startswith('attachments') for f in rep.findings)


def test_attachment_positive_status_without_observed_at_is_structurally_invalid():
    doc=read('robot_state.husky_swappable.json')
    del doc['attachments'][0]['observed_at']
    rep=RobotStateValidator().check(doc,context=context('husky_swappable'))
    assert not rep.valid
    assert any(f.code=='SCHEMA.REQUIRED' for f in rep.findings)
    # Explicit UNKNOWN remains structurally valid without an observation time.
    doc['attachments'][0] = {'mount_id': 'base_platform', 'status': 'UNKNOWN'}
    assert RobotStateValidator().check(doc,context=context('husky_swappable')).valid


def test_missing_report_resolution_requests_source_not_default():
    doc=read('robot_state.husky_swappable.json')
    doc.pop('attachments')
    result=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc,context=context('husky_swappable'))
    assert any(a.path=='attachments' and a.action=='REQUEST_SOURCE' and a.outcome=='REQUIRED_SOURCE' for a in result.actions)
    assert 'attachments' not in result.candidate
    assert result.snapshot_outcome=='REJECT_SNAPSHOT'


def test_fixed_robot_no_attachment_resolution_action():
    result=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(read('robot_state.husky_fixed.json'),context=context('husky_fixed'))
    assert not any(a.path=='attachments' for a in result.actions)
    assert result.snapshot_outcome=='VALID_SNAPSHOT'


def test_resolution_action_allowlist_is_exact():
    from backbone_contracts.resolution.actions import ALLOWED_ACTIONS
    assert ALLOWED_ACTIONS==frozenset({'MARK_UNKNOWN','REMOVE_FIELD','REQUEST_SOURCE'})
    assert 'attachments' in load_all_rules().rules
    for m in ['strict','assisted','flexible']:
        assert set(load_policy(m).allowed_actions)<=ALLOWED_ACTIONS


def test_request_source_policy_does_not_fabricate_attachment():
    doc=read('robot_state.husky_swappable.json')
    doc.pop('attachments')
    for mode in ('STRICT','ASSISTED','FLEXIBLE'):
        result=ResolutionEngine(mode, document_type='robot_state').resolve(doc,context=context('husky_swappable'))
        assert 'attachments' not in result.candidate
        assert result.snapshot_outcome=='REJECT_SNAPSHOT'


def test_transactional_offline_update_and_clone():
    st=RobotState.from_dict(read('robot_state.husky_swappable.json'))
    clone=st.clone()
    st.update({'status_message':'For offline inspection'})
    assert clone.to_dict()['status_message'] != st.to_dict()['status_message']
    prior=st.to_dict()
    with pytest.raises(ContractValidationError):
        st.update({'attachments':[{'mount_id':'base_platform','status':'ATTACHED'}]})
    assert st.to_dict()==prior


def test_set_attachments_transactionally_with_context():
    st=RobotState.from_dict(read('robot_state.husky_swappable.json'))
    st.set_attachments([{'mount_id':'base_platform','status':'EMPTY', 'observed_at': '2026-10-19T12:00:00Z'}],context=context('husky_swappable'))
    assert st.attachments[0]['status']=='EMPTY'
    with pytest.raises(ContractValidationError):
        st.set_attachments([{'mount_id':'unknown_mount','status':'EMPTY', 'observed_at': '2026-10-19T12:00:00Z'}],context=context('husky_swappable'))
    assert st.attachments[0]['mount_id']=='base_platform'


def test_tool_change_atomic_multiple_fields():
    st=RobotState.from_dict(read('robot_state.tool_gripper.json'))
    st.update({'attachments':read('robot_state.tool_camera.json')['attachments'],
               'subsystems':read('robot_state.tool_camera.json')['subsystems']},
              context=context('tool_changer'))
    assert st.attachments[0]['attachment_id']=='inspection_camera_01'
    assert 'grippers' not in st.subsystems


def test_atomic_save_roundtrip(tmp_path):
    st=RobotState.from_dict(read('robot_state.tool_gripper.json'))
    f=tmp_path/'state.json'
    st.save(f,context=context('tool_changer'))
    assert RobotState.load(f,context=context('tool_changer')).attachments[0]['status']=='ATTACHED'
    with pytest.raises(FileExistsError): st.save(f)


def test_offline_cli_set_atomic_and_safe(tmp_path,capsys):
    path=tmp_path/'state.json'
    path.write_text((EX/'robot_state.husky_swappable.json').read_text())
    profile=EX/'profile_contexts/husky_swappable.profile_context.json'
    rc=main(['set', 'robot_state',str(path),'attachments',json.dumps([{'mount_id':'base_platform','status':'EMPTY', 'observed_at': '2026-10-19T12:00:00Z'}]),'--json','--profile',str(profile)])
    assert rc==0
    assert read_json(path)['attachments'][0]['status']=='EMPTY'
    rc=main(['get', 'robot_state',str(path),'attachments','--json'])
    assert rc==0 and 'base_platform' in capsys.readouterr().out
    before=path.read_bytes()
    rc=main(['set', 'robot_state',str(path),'attachments',json.dumps([{'mount_id':'base_platform','status':'ATTACHED'}]),'--json','--profile',str(profile)])
    assert rc==2 and path.read_bytes()==before


def read_json(path):
    return json.loads(path.read_text())


def test_cli_validate_context(capsys):
    rc=main(['validate', 'robot_state',str(EX/'robot_state.tool_camera.json'),'--profile',str(EX/'profile_contexts/tool_changer.profile_context.json')])
    assert rc==0
    out=json.loads(capsys.readouterr().out)
    assert out['snapshot_outcome']=='VALID_SNAPSHOT'


def test_cli_resolve_missing_mount(capsys,tmp_path):
    doc=read('robot_state.tool_camera.json')
    doc.pop('attachments')
    f=tmp_path/'missing.json'
    f.write_text(json.dumps(doc))
    rc=main(['resolve', 'robot_state',str(f),'--mode','ASSISTED','--profile',str(EX/'profile_contexts/tool_changer.profile_context.json')])
    assert rc==2
    out=json.loads(capsys.readouterr().out)
    assert out['snapshot_outcome']=='REJECT_SNAPSHOT'
    assert any(a['action']=='REQUEST_SOURCE' and a['path']=='attachments' for a in out['actions'])


def test_stale_sequence_and_duplicate_rejected(tmp_path):
    doc=read('robot_state.husky_swappable.json')
    path=tmp_path/'snap.json'
    from backbone_contracts.state.service import RobotStateService
    from backbone_contracts.storage.registry_paths import RegistryPaths
    root = tmp_path / 'registry_root'
    paths = RegistryPaths(root)
    # Use the fixture's actual identity, without inventing a registration.
    from backbone_contracts.storage.profile_repository import ProfileRepository
    profile = context('husky_swappable').profile
    ProfileRepository(root).register_revision(profile)
    service = RobotStateService.for_registered_robot(root, doc['robot_id'])
    service.accept(RobotState.from_dict(doc))
    with pytest.raises(SnapshotConflictError):
        service.accept(RobotState.from_dict(doc))
    newer = deepcopy(doc)
    newer['sequence'] += 1
    newer['timestamp'] = '2026-10-19T12:00:01Z'
    service.accept(RobotState.from_dict(newer))
    assert service.current().sequence == 43


def test_no_ros_kafka_dependency():
    import ast
    # Source-level check: no ROS2 or Kafka imports in standalone package.
    for source in (BASE / 'backbone_contracts').rglob('*.py'):
        tree = ast.parse(source.read_text(encoding='utf-8'))
        names = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.append(node.module)
        assert not any(name.split('.')[0] in {'rclpy', 'rospy', 'kafka', 'confluent_kafka'} for name in names)


def test_invalid_example_rejected():
    doc=read('invalid/robot_state.attached_no_id.json')
    assert not RobotStateValidator().check(doc,context=context('husky_swappable')).valid
