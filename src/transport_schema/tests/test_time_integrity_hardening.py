"""Fail-closed time handling, offline registry integrity and atomic acceptance."""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from pathlib import Path
from multiprocessing import get_context
import json
import os

import pytest

from backbone_contracts import RobotState, RobotStateValidator, StateContext, RobotStateProfileContext
from backbone_contracts.cli import main
from backbone_contracts.errors import ConfigurationError, ContractValidationError, SnapshotConflictError, DocumentParseError
from backbone_contracts.state.service import RobotStateService
from backbone_contracts.storage.profile_repository import ProfileRepository
from backbone_contracts.storage.registry_paths import RegistryPaths

EX = Path(__file__).resolve().parents[1] / 'examples' / 'robot_states'


def state(name='robot_state.husky_fixed.json'):
    return json.loads((EX / name).read_text(encoding='utf-8'))


def register(root: Path, name='husky_fixed'):
    p = RobotStateProfileContext.load(EX / 'profile_contexts' / (name + '.profile_context.json'))
    repo = ProfileRepository(root)
    repo.register_revision(p)
    return repo, p


def _accept_in_process(root: str, name: str, start_event) -> str:
    """Import inside child to check cross-process sidecar locking."""
    start_event.wait(timeout=10)
    from backbone_contracts import RobotState
    from backbone_contracts.state.service import RobotStateService
    from pathlib import Path
    import json
    try:
        doc = json.loads((Path(__file__).resolve().parents[1] / 'examples' / 'robot_states' / name).read_text())
        RobotStateService.for_registered_robot(root, doc['robot_id']).accept(RobotState.from_dict(doc))
        return 'ACCEPTED'
    except SnapshotConflictError:
        return 'STALE'


def test_age_limit_without_reference_time_is_a_configuration_error():
    with pytest.raises(ConfigurationError, match='max_age_s requires'):
        StateContext(max_age_s=5)
    with pytest.raises(ConfigurationError, match='require_fresh_observations'):
        StateContext(max_observation_age_s=5)
    with pytest.raises(ConfigurationError, match='explicit reference time'):
        StateContext(require_fresh_observations=True, max_observation_age_s=5)
    with pytest.raises(ValueError, match='max_observation_age_s'):
        StateContext(now=datetime.now(timezone.utc), require_fresh_observations=True)
    assert StateContext(now=datetime.now(timezone.utc), max_age_s=5).max_age_s == 5


def test_cli_max_age_uses_current_utc_and_cannot_silently_pass(tmp_path, capsys):
    p = tmp_path / 'old.json'
    p.write_text(json.dumps(state()), encoding='utf-8')
    rc = main(['validate', 'robot_state', str(p), '--max-age', '5'])
    output = capsys.readouterr().out
    assert rc == 2
    assert 'STATE.STALE_SNAPSHOT' in output
    rc = main(['validate', 'robot_state', str(p), '--max-observation-age', '5'])
    assert rc == 2
    assert 'STATE.STALE_OBSERVATION' in capsys.readouterr().out


@pytest.mark.parametrize('source,selector', [
    ('gripper', 'state'), ('attachment', 'status'), ('faults', 'status')
])
def test_positive_claim_requires_observation_time_unknown_may_omit(source, selector):
    name = 'robot_state.tool_gripper.json' if source in ('gripper', 'attachment') else 'robot_state.husky_fixed.json'
    doc = state(name)
    if source == 'gripper':
        node = doc['subsystems']['grippers'][0]
    elif source == 'attachment':
        node = doc['attachments'][0]
    else:
        node = doc['faults']
    node.pop('observed_at', None)
    assert not RobotStateValidator().check(doc).valid
    if source == 'gripper':
        node['state'] = 'UNKNOWN'
    elif source == 'attachment':
        node.clear()
        node.update(mount_id='arm_tool_flange', status='UNKNOWN')
    else:
        node['status'] = 'UNKNOWN'
        node.pop('active', None)
    assert RobotStateValidator().check(doc).valid


def test_stale_future_conflicting_observation_reported_not_rewritten():
    doc = state()
    t = datetime.fromisoformat(doc['timestamp'].replace('Z','+00:00'))
    ctx = StateContext(now=t+timedelta(seconds=30), require_fresh_observations=True,
                       max_observation_age_s=10)
    report = RobotStateValidator().check(doc, context=ctx)
    assert any(f.code=='STATE.STALE_OBSERVATION' and f.path=='faults.observed_at' for f in report.findings)
    assert doc['faults']['observed_at'] == doc['timestamp']
    future = deepcopy(doc)
    future['faults']['observed_at'] = (t + timedelta(seconds=10)).isoformat().replace('+00:00', 'Z')
    report = RobotStateValidator().check(future)
    assert any(f.code == 'STATE.OBSERVATION_AFTER_SNAPSHOT' and f.blocking for f in report.findings)
    ctx_future = StateContext(now=t - timedelta(seconds=10))
    report = RobotStateValidator().check(doc, context=ctx_future)
    assert any(f.code=='STATE.FUTURE_TIMESTAMP' for f in report.findings)


def test_immutable_revision_register_activate_and_idempotent_attempts(tmp_path):
    repo, p = register(tmp_path)
    path = repo.paths.profile_revision(p.data['robot_id'], p.data['profile_revision'])
    digest = repo.paths.profile_digest(p.data['robot_id'], p.data['profile_revision'])
    assert len(digest.read_text().strip()) == 64
    with pytest.raises(FileExistsError):
        repo.register_revision(p)
    different = deepcopy(dict(p.data))
    different['subsystems']['mobile_base'] = not different['subsystems']['mobile_base']
    with pytest.raises(FileExistsError):
        repo.register_revision(different)
    assert not repo.paths.active_profile(p.data['robot_id']).exists()  # activation separate
    repo.activate(p.data['robot_id'], p.data['profile_revision'])
    assert repo.active(p.data['robot_id']).data == p.data
    tampered = deepcopy(dict(p.data))
    tampered['profile_revision'] = p.data['profile_revision']
    tampered['subsystems']['mobile_base'] = not tampered['subsystems']['mobile_base']
    path.write_text(json.dumps(tampered), encoding='utf-8')
    with pytest.raises(ConfigurationError, match='integrity failure'):
        repo.revision(p.data['robot_id'], p.data['profile_revision'])
    with pytest.raises(ConfigurationError):
        repo.active(p.data['robot_id'])
    with pytest.raises(ConfigurationError):
        RobotStateService.for_registered_robot(tmp_path, p.data['robot_id']).accept(
            RobotState.from_dict(state()))


def test_missing_digest_and_conflicting_active_revision_block(tmp_path):
    repo, p = register(tmp_path)
    repo.activate(p.data['robot_id'], p.data['profile_revision'])
    active = repo.paths.active_profile(p.data['robot_id'])
    altered = deepcopy(dict(p.data))
    altered['subsystems']['mobile_base'] = False
    active.write_text(json.dumps(altered))
    with pytest.raises(ConfigurationError, match='differs'):
        repo.active(p.data['robot_id'])
    with pytest.raises(FileNotFoundError):
        repo.activate(p.data['robot_id'], 'not_registered')
    repo.paths.profile_digest(p.data['robot_id'], p.data['profile_revision']).unlink()
    with pytest.raises(ConfigurationError, match='no integrity digest'):
        repo.revision(p.data['robot_id'], p.data['profile_revision'])


def test_corrupted_latest_is_not_overwritten_by_new_snapshot(tmp_path):
    register(tmp_path)
    service = RobotStateService.for_registered_robot(tmp_path, 'husky_01')
    service.path.parent.mkdir(parents=True)
    service.path.write_text('{garbage', encoding='utf-8')
    with pytest.raises(DocumentParseError):
        service.accept(RobotState.from_dict(state()))
    assert service.path.read_text() == '{garbage'


def test_atomic_write_failure_preserves_previous_accepted_snapshot(tmp_path, monkeypatch):
    import backbone_contracts.storage.json_store as storage
    register(tmp_path)
    service = RobotStateService.for_registered_robot(tmp_path, 'husky_01')
    doc = state()
    service.accept(RobotState.from_dict(doc))
    original = service.path.read_bytes()
    later = deepcopy(doc)
    later['sequence'] += 1
    later['timestamp'] = '2026-10-19T12:00:02Z'
    original_replace = storage.os.replace
    def fail_replace(src, dst):
        if Path(dst) == service.path:
            raise OSError('injected interruption')
        return original_replace(src,dst)
    monkeypatch.setattr(storage.os,'replace',fail_replace)
    with pytest.raises(OSError, match='injected interruption'):
        service.accept(RobotState.from_dict(later))
    assert service.path.read_bytes() == original


def test_sequence_reset_requires_explicit_restart_policy(tmp_path):
    register(tmp_path)
    service = RobotStateService.for_registered_robot(tmp_path, 'husky_01')
    doc = state()
    service.accept(RobotState.from_dict(doc))
    restart = deepcopy(doc)
    restart['sequence'] = 0
    restart['timestamp'] = '2026-10-19T12:00:10Z'
    with pytest.raises(SnapshotConflictError):
        service.accept(RobotState.from_dict(restart))


def test_two_independent_processes_cannot_accept_same_sequence(tmp_path):
    register(tmp_path)
    ctx = get_context('spawn')
    with ctx.Manager() as manager:
        event = manager.Event()
        with ProcessPoolExecutor(max_workers=2, mp_context=ctx) as pool:
            a = pool.submit(_accept_in_process, str(tmp_path), 'robot_state.husky_fixed.json', event)
            b = pool.submit(_accept_in_process, str(tmp_path), 'robot_state.husky_fixed.json', event)
            event.set()
            results = [a.result(timeout=30), b.result(timeout=30)]
    assert sorted(results) == ['ACCEPTED', 'STALE']
    assert RobotStateService.for_registered_robot(tmp_path, 'husky_01').current().sequence == state()['sequence']
