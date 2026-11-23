"""Offline workbench must delegate to the original contracts, not invent approval."""
from __future__ import annotations

import base64
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from threading import Thread
from zipfile import ZipFile
import http.client
import json

import pytest

from gui.server import (
    AppHandler, ThreadingHTTPServer, _expand_file, import_payload,
    load_demo_documents, load_demo_templates,
)
from gui.services import (
    evaluate_task, guess_kind, parse_workspace, project_version, resolve_document, validate_document,
    validate_workspace,
)


ROOT = Path(__file__).resolve().parents[2] / 'src' / 'transport_schema'
DEMO = (
    'policy_workflow/transport.task.json',
    'policy_workflow/transport.policy.json',
    'policy_workflow/rules/transport.rule.json',
    'policy_workflow/rules/navigation.rule.json',
    'robot_profiles/husky_01_profile.json',
    'capabilities/husky_01_capabilities.json',
    'operating_contexts/husky_01_operating_context.json',
    'semantic_zones/semantic_zones.json',
    'environment_resources/env_ground_floor.json',
    'environment_resources/env_site.json',
    'environment_resources/env_lab.json',
    'issue_policies/issue_policies.example.json',
)


def doc(name):
    return json.loads((ROOT / 'examples' / name).read_text(encoding='utf-8'))


def make(kind, value, id='test', path='test.json'):
    return {'id': id, 'kind': kind, 'path': path,
            'text': json.dumps(value, allow_nan=False)}


@pytest.fixture(scope='module')
def demo():
    return [make(guess_kind(doc(p), p), doc(p), id=f'd{i}', path=p)
            for i, p in enumerate(DEMO)]


def test_import_12_documents_and_verify_exact_policy(demo):
    report = validate_workspace(demo)
    assert report['summary']['documents'] == len(DEMO)
    assert report['summary']['rejected'] == 0
    policy = next(item for item in report['documents'] if item['kind'] == 'verification_policy')
    assert policy['report']['decision'] == 'VALID'
    assert any(link['relation'] == 'verification_policy_ref' and link['status'] == 'RESOLVED'
               for link in report['links'])
    task = next(item for item in report['documents'] if item['kind'] == 'task')
    assert task['report']['decision'] == 'REVIEW_REQUIRED'
    assert any(f['code'] == 'TASK.PAYLOAD_MASS' for f in task['report']['findings'])


def test_gui_capacity_fixtures_use_existing_task_validation():
    templates = load_demo_templates()['templates']
    assert {'screening_transport_over_capacity', 'screening_profile_capacity'} <= {
        template['id'] for template in templates}
    task = json.loads((ROOT / 'demo/screening/transport.capacity_exceeded.fixture.json').read_text())
    profile = json.loads((ROOT / 'demo/screening/robot_profile.capacity.fixture.json').read_text())
    report = validate_workspace([make('task', task, 'capacity_task'),
                                 make('robot_profile', profile, 'capacity_profile')])
    entry = next(item for item in report['documents'] if item['id'] == 'capacity_task')
    assert entry['report']['decision'] == 'REJECTED'
    assert any(f['code'] == 'TASK.PAYLOAD_CAPACITY_EXCEEDED'
               for f in entry['report']['findings'])


def test_dependency_graph_exact_contextual_and_nested_links(demo):
    report = validate_workspace(demo)
    links = report['links']
    task = demo[0]['id']
    assert any(link['source'] == task and link['relation'] == 'verification_policy_ref'
               and link['status'] == 'RESOLVED' and link['target'] == demo[1]['id']
               and link['writable'] and link['path'] == ['verification_policy_ref']
               for link in links)
    assert any(link['source'] == task and link['relation'] == 'robot_id'
               and link['status'] == 'CONTEXTUAL' and not link['writable']
               for link in links)
    assert any(link['source'] == task and link['relation'] == 'source.zone_ref'
               and link['target_kind'] == 'semantic_zones' and link['status'] == 'CONTEXTUAL'
               and link['writable'] for link in links)
    assert any(link['source'] == demo[7]['id'] and link['target_kind'] == 'environment_resource'
               and link['status'] == 'RESOLVED' for link in links)
    assert any(link['source'] == demo[6]['id'] and link['relation'] == 'authorized_zone_refs.0'
               and link['status'] == 'CONTEXTUAL' for link in links)
    assert any(link['source'] == demo[6]['id'] and link['relation'] == 'allowed_room_refs.0'
               and link['status'] == 'CONTEXTUAL' for link in links)
    assert all(link['scope'] in ('CONTRACT', 'EXECUTION') for link in links)


def test_robot_state_dependency_requires_matching_profile_revision():
    state = doc('robot_states/robot_state.husky_fixed.json')
    profile = doc('robot_profiles/husky_01_profile.json')
    assert state['robot_id'] == profile['robot_id']
    assert state['profile_revision'] != profile['profile_revision']
    report = validate_workspace([make('robot_state', state, 'state'),
                                 make('robot_profile', profile, 'profile')])
    link = next(item for item in report['links'] if item['source'] == 'state'
                and item['target_kind'] == 'robot_profile')
    assert link['identity'] == {'robot_id': 'husky_01',
                                'profile_revision': state['profile_revision']}
    assert link['status'] == 'MISSING' and link['target'] is None
    assert link['writable'] is False


def test_dependency_graph_missing_ambiguous_and_external(demo):
    task = deepcopy(doc('policy_workflow/transport.task.json'))
    task['verification_policy_ref'] = {'policy_id': 'absent', 'policy_revision': 7}
    report = validate_workspace([make('task', task, 'only_task')])
    missing = next(link for link in report['links']
                   if link['relation'] == 'verification_policy_ref')
    assert missing['status'] == 'MISSING' and missing['target'] is None
    assert missing['identity'] == {'policy_id': 'absent', 'policy_revision': 7}

    report = validate_workspace(demo + [dict(demo[1], id='duplicate_policy')])
    ambiguous = next(link for link in report['links']
                     if link['source'] == demo[0]['id'] and link['relation'] == 'verification_policy_ref')
    assert ambiguous['status'] == 'AMBIGUOUS' and ambiguous['target'] is None

    registration = doc('spatial_registrations/REG_LAB_BIM_TO_F0.example.json')
    report = validate_workspace([make('spatial_registration', registration, 'registration')])
    source = next(link for link in report['links'] if link['relation'] == 'source')
    assert source['status'] == 'EXTERNAL' and source['target'] is None and not source['writable']


def test_dependency_graph_execution_and_revision_exactness(demo):
    feedback = doc('feedback/event.transport.stage.example.json')
    feedback.update(task_id='transport_demo_001', task_revision=999)
    report = validate_workspace(demo + [make('feedback', feedback, 'feedback')])
    edge = next(link for link in report['links'] if link['source'] == 'feedback'
                and link['relation'] == 'task_id.task_revision')
    assert edge['scope'] == 'EXECUTION' and edge['status'] == 'MISSING'


def test_orphan_feedback_is_rejected(demo):
    feedback = doc('feedback/event.transport.stage.example.json')
    feedback['task_id'] = 'NO_SUCH_TASK'
    documents = demo + [make('feedback', feedback, 'orphan')]
    report = validate_workspace(documents)
    entry = next(x for x in report['documents'] if x['id'] == 'orphan')
    assert entry['report']['decision'] == 'REJECTED'
    assert any(f['code'] == 'GUI.FEEDBACK_TASK_MISSING' for f in entry['report']['findings'])
    with pytest.raises(ValueError, match='Unrelated feedback'):
        evaluate_task(documents, 'd0', execution_id='execution_01',
                      started_at='2026-11-03T10:00:00Z',
                      evaluated_at='2026-11-03T10:05:00Z', max_feedback_age_s=300)


def test_feedback_robot_mismatch_is_rejected(demo):
    feedback = doc('feedback/event.transport.stage.example.json')
    feedback.update(task_id='transport_demo_001', task_revision=4, robot_id='WRONG_ROBOT')
    report = validate_workspace(demo + [make('feedback', feedback, 'bad_robot')])
    entry = next(x for x in report['documents'] if x['id'] == 'bad_robot')
    assert any(f['code'] == 'GUI.FEEDBACK_ROBOT_MISMATCH' for f in entry['report']['findings'])


def test_duplicate_identity_is_error(demo):
    duplicated = dict(demo[1], id='copy', path='copied_policy.json')
    report = validate_workspace(demo + [duplicated])
    assert report['summary']['rejected'] >= 2
    entries = [x for x in report['documents'] if x['kind'] == 'verification_policy']
    assert all(any(f['code'] == 'GUI.DUPLICATE_IDENTITY' for f in x['report']['findings']) for x in entries)


def test_strict_json_rejects_duplicate_keys_and_nonfinite():
    docs = [{'id': 'bad', 'path': 'bad.json', 'kind': 'task',
             'text': '{"task_id":"a", "task_id":"b"}'}]
    report = validate_workspace(docs)
    assert report['documents'][0]['report']['decision'] == 'REJECTED'
    assert any(f['code'] == 'JSON.PARSE' for f in report['documents'][0]['report']['findings'])
    docs[0]['text'] = '{"value":1e999}'
    assert validate_workspace(docs)['documents'][0]['report']['decision'] == 'REJECTED'


def test_invalid_policy_target_is_rejected(demo):
    docs = deepcopy(demo)
    policy = json.loads(docs[1]['text'])
    policy['requirements'][0]['target']['check_id'] = 'NOT_ENABLED'
    docs[1]['text'] = json.dumps(policy)
    result = validate_workspace(docs)
    policy_result = next(r for r in result['documents'] if r['id'] == 'd1')
    assert policy_result['report']['decision'] == 'REJECTED'
    assert any(f['code'] == 'POLICY.INVALID_TARGET' for f in policy_result['report']['findings'])


def test_resolution_is_non_mutating_and_admission_is_not_given(demo):
    before = deepcopy(demo)
    result = resolve_document(demo, 'd0', 'ASSISTED')
    assert demo == before
    assert result['applied'] is False
    assert result['resolution']['snapshot_outcome'] != 'ACCEPT_SNAPSHOT'
    assert result['resolution']['actions']


def test_unregistered_rule_override_refused(demo):
    bad_rules = {'version': 2, 'document_type': 'task', 'schema_name': 'task.schema.json',
                 'rules': {'unregistered.path': {'on_missing': [{'action': 'REQUEST_SOURCE'}]}}}
    docs = demo + [make('resolution_rules', bad_rules, 'rule_override')]
    result = validate_workspace(docs)
    entry = next(x for x in result['documents'] if x['id'] == 'rule_override')
    assert entry['report']['decision'] == 'REJECTED'
    with pytest.raises(ValueError, match='Unregistered rule fields'):
        resolve_document(docs, 'd0', 'ASSISTED')


def test_mismatched_loaded_policy_mode_rejected(demo):
    selection = {'version': 1, 'document_type': 'task',
                 'resolution_policy': {'default': 'STRICT', 'overrides': {}}}
    docs = demo + [make('resolution_selection', selection, 'selection')]
    with pytest.raises(ValueError, match='Selected mode differs'):
        resolve_document(docs, 'd0', 'ASSISTED')


def test_evaluation_preserves_unknown_trust(demo):
    result = evaluate_task(demo, 'd0', execution_id='execution_01',
                           started_at='2026-11-03T10:00:00Z',
                           evaluated_at='2026-11-03T10:05:00Z', max_feedback_age_s=300)
    assert result['evidence_trust'] == 'NONE'
    assert result['evaluation']['outcome'] != 'VERIFIED_COMPLETED'
    assert result['runtime_admission'] == 'NOT_ASSESSED'



def test_feedback_for_another_loaded_task_is_excluded(demo):
    other_task = doc('tasks/navigation.example.json')
    foreign_feedback = doc('feedback/event.transport.stage.example.json')
    foreign_feedback['task_id'] = other_task['task_id']
    foreign_feedback['task_revision'] = other_task['task_revision']
    foreign_feedback['robot_id'] = other_task['robot_id']
    foreign_feedback['execution_id'] = 'other_execution'
    documents = demo + [make('task', other_task, 'other_task'),
                        make('feedback', foreign_feedback, 'other_feedback')]
    result = evaluate_task(documents, 'd0', execution_id='execution_01',
                           started_at='2026-11-03T10:00:00Z',
                           evaluated_at='2026-11-03T10:05:00Z', max_feedback_age_s=300)
    assert result['feedback_count'] == 0
    assert result['other_task_feedback_excluded'] == ['test.json']
    assert result['evidence_trust'] == 'NONE'


def test_import_batch_splits_feedback():
    first = doc('feedback/event.transport.stage.example.json')
    second = deepcopy(first)
    second['event_id'] = 'second'
    result = import_payload({'filename': 'events.json', 'text': json.dumps([first, second])})
    assert len(result['documents']) == 2
    assert all(item['kind'] == 'feedback' for item in result['documents'])


def test_workspace_export_import_round_trip(demo):
    raw = json.dumps({'format': 'backbone-gui-workspace-v1', 'documents': demo})
    imported = import_payload({'filename': 'workspace.json', 'text': raw})
    assert len(imported['documents']) == len(demo)
    assert imported['documents'][0]['kind'] == 'task'
    assert parse_workspace([dict(id='new', **imported['documents'][0])])[0].kind == 'task'


def test_zip_import_filters_traversal_and_schema():
    buffer = BytesIO()
    with ZipFile(buffer, 'w') as archive:
        archive.writestr('../traversal.json', '{"task_id":"bad"}')
        archive.writestr('schema/task.schema.json', '{"type":"object"}')
        archive.writestr('task.json', json.dumps(doc('policy_workflow/transport.task.json')))
    result = import_payload({'filename': 'uploaded.zip',
                             'data_base64': base64.b64encode(buffer.getvalue()).decode('ascii')})
    assert len(result['documents']) == 1
    assert result['documents'][0]['kind'] == 'task'
    assert result['skipped'] >= 2


def test_validate_selected_uses_loaded_context_without_validating_every_document(demo):
    full = validate_workspace(demo)
    selected = validate_document(demo, 'd0')
    assert selected['summary']['documents'] == 1
    assert selected['summary']['scope'] == 'OFFLINE_SELECTED_DOCUMENT_NOT_RUNTIME_ADMISSION'
    assert selected['documents'] == [next(item for item in full['documents'] if item['id'] == 'd0')]
    assert selected['links'] == [link for link in full['links'] if link['source'] == 'd0']
    assert all(link['source'] == 'd0' for link in selected['links'])

    # An unrelated malformed draft is not validated, but it remains loaded
    # as reference context. No other document gets a VALID outcome.
    other = {'id': 'bad_unrelated', 'kind': 'task', 'path': 'bad.json',
             'text': '{invalid'}
    focused = validate_document(demo + [other], 'd0')
    assert focused['documents'] == selected['documents']
    assert focused['summary']['documents'] == 1


def test_validate_selected_keeps_schema_errors_and_workspace_duplicates(demo):
    invalid = deepcopy(demo[0])
    value = json.loads(invalid['text'])
    value['schema_version'] = False
    invalid['text'] = json.dumps(value)
    result = validate_document([invalid], invalid['id'])
    assert result['documents'][0]['report']['decision'] == 'REJECTED'
    assert not result['documents'][0]['schema_valid']

    duplicate = dict(demo[0], id='another-id', path='duplicate.json')
    result = validate_document(demo + [duplicate], 'd0')
    assert any(f['code'] == 'GUI.DUPLICATE_IDENTITY'
               for f in result['documents'][0]['report']['findings'])
    with pytest.raises(ValueError, match='Selected document not loaded'):
        validate_document(demo, 'not-loaded')
    with pytest.raises(ValueError, match='Selected document not loaded'):
        validate_document(demo, False)


def test_http_local_service_smoke(demo):
    server = ThreadingHTTPServer(('127.0.0.1', 0), AppHandler)
    server.daemon_threads = True
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=30)
        connection.request('GET', '/api/meta')
        response = connection.getresponse()
        meta = json.loads(response.read())
        assert response.status == 200 and meta['version'] == project_version()
        connection.request('GET', '/dependencies.js')
        response = connection.getresponse()
        assert response.status == 200 and b'depRefresh' in response.read()
        connection.request('GET', '/app.js')
        response = connection.getresponse()
        assert response.status == 200 and b'runValidation' in response.read()
        connection.request('POST', '/api/validate', body=json.dumps({'documents': demo}),
                           headers={'Content-Type': 'application/json'})
        response = connection.getresponse()
        result = json.loads(response.read())
        assert response.status == 200 and result['ok'] is True
        assert result['result']['summary']['documents'] == len(demo)
        connection.request('POST', '/api/validate',
                           body=json.dumps({'documents': demo, 'file_id': 'd0'}),
                           headers={'Content-Type': 'application/json'})
        response = connection.getresponse()
        result = json.loads(response.read())
        assert response.status == 200 and result['ok'] is True
        assert result['result']['summary']['documents'] == 1
        assert result['result']['documents'][0]['id'] == 'd0'
        connection.request('POST', '/api/validate',
                           body=json.dumps({'documents': demo, 'file_id': 'does-not-exist'}),
                           headers={'Content-Type': 'application/json'})
        response = connection.getresponse()
        result = json.loads(response.read())
        assert response.status == 400 and result['code'] == 'INVALID_REQUEST'
        connection.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_http_command_preflight_with_explicit_state():
    command = doc('commands/start.example.json')
    robot = doc('robot_states/robot_state.husky_fixed.json')
    robot['timestamp'] = '2026-10-29T17:00:08Z'
    robot['subsystems']['mobile_base']['localization']['observed_at'] = robot['timestamp']
    robot['subsystems']['mobile_base']['velocity']['observed_at'] = robot['timestamp']
    robot['faults']['observed_at'] = robot['timestamp']
    for power in robot.get('power', {}).get('sources', []):
        power['observed_at'] = robot['timestamp']
    documents = [make('command', command, 'command'),
                 make('task', doc('tasks/navigation.example.json'), 'task'),
                 make('robot_state', robot, 'state')]
    server = ThreadingHTTPServer(('127.0.0.1', 0), AppHandler)
    server.daemon_threads = True
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=15)
        connection.request('POST', '/api/check-command', body=json.dumps({
            'documents': documents, 'file_id': 'command', 'robot_state_id': 'state',
            'current_state': 'READY', 'now': '2026-10-29T17:00:10Z',
            'max_age_s': 60, 'max_state_age_s': 5,
        }), headers={'Content-Type': 'application/json'})
        response = connection.getresponse()
        value = json.loads(response.read())
        assert response.status == 200 and value['ok'] is True
        assert value['result']['assessment']['status'] == 'ELIGIBLE_FOR_EXECUTOR_REVIEW'
        assert value['result']['assessment']['dispatch_authorized'] is False
        connection.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_evidence_record_binding_is_visible_but_never_trusted_offline(demo):
    task = doc('policy_workflow/transport.task.json')
    record = {'schema_version': '1.1', 'event_id': 'arrival_pose_record',
              'task_id': task['task_id'], 'task_revision': task['task_revision'],
              'execution_id': 'execution_01', 'robot_id': task['robot_id'],
              'event_at': '2026-11-03T10:01:00Z',
              'captured_at': '2026-11-03T10:00:59Z', 'event_type': 'pose',
              'pose': {key: val for key, val in task['source']['arrival_pose'].items()
                       if key in ('frame_id', 'position', 'orientation')}}
    binding = {'event_id': 'arrival_pose_record', 'phase': 'completion',
               'checkpoint': 'source_arrival', 'check_id': 'goal_position',
               'provider_id': 'pose_provider', 'method': 'pose_estimate'}
    loaded = demo + [make('auto', record, 'source_pose'),
                     make('auto', binding, 'source_pose_binding')]
    result = evaluate_task(loaded, 'd0', execution_id='execution_01',
                           started_at='2026-11-03T10:00:00Z',
                           evaluated_at='2026-11-03T10:05:00Z', max_feedback_age_s=300)
    assert result['evidence_record_count'] == 1
    assert result['evidence_binding_count'] == 1
    assert result['evidence_trust'] == 'NONE'
    assert result['evaluation']['verification']['adapted_evidence_count'] == 1
    assert result['evaluation']['outcome'] != 'VERIFIED_COMPLETED'


def test_curated_demo_covers_top_level_gui_document_kinds():
    from gui.services import SCHEMA_BY_KIND
    documents = load_demo_documents()['documents']
    assert len(documents) == len(json.loads((ROOT / 'demo/manifest.json').read_text())['load_demo'])
    assert set(SCHEMA_BY_KIND) <= {d['kind'] for d in documents}
    assert len({d['path'] for d in documents}) == len(documents)
    report = validate_workspace([dict(id=f'demo_{i}', **d)
                                 for i, d in enumerate(documents)])
    rejected = {item['path'] for item in report['documents']
                if item['report']['decision'] == 'REJECTED'}
    # Deliberately unregistered crane Cartesian frames must be rejected, not treated as admissible.
    assert rejected == {'tasks/lifting_cartesian.json', 'tasks/lifting_hook_pose.json'}
    # Offline samples may require review; they do not grant execution or evidence trust.
    assert report['summary']['review_required'] > 0


def test_curated_templates_copy_actual_demo_documents():
    templates = load_demo_templates()['templates']
    families = {json.loads(t['text']).get('task_type') for t in templates
                if t['kind'] == 'task'}
    assert families == {'navigation', 'transport', 'inspection', 'composite', 'lifting'}
    assert {t['group'] for t in templates} >= {
        'Tasks', 'Robot & environment', 'Policies & verification',
        'Configuration', 'Advanced · execution & evidence',
    }
    assert any(t['kind'] == 'review' and t['group'].startswith('Advanced')
               for t in templates)
    assert all(json.loads(t['text']) for t in templates)


def test_missing_demo_folder_creates_only_blank_invalid_draft(tmp_path, monkeypatch):
    import gui.server as server
    folder = tmp_path / 'demo'
    monkeypatch.setattr(server, 'DEMO_ROOT', folder)
    result = load_demo_documents()
    assert (folder / '_empty.json').read_text(encoding='utf-8') == '{}\n'
    assert result['documents'] == [{'path': '_empty.json', 'kind': 'other',
                                    'text': '{}\n'}]
    assert load_demo_templates()['templates'][0]['kind'] == 'other'
    # Fallback is clearly not a valid task/profile or a hidden defaults provider.
    assert 'missing' in result['message'].lower()


def test_demo_manifest_cannot_read_outside_fixed_folder(tmp_path, monkeypatch):
    import gui.server as server
    folder = tmp_path / 'demo'
    folder.mkdir()
    (tmp_path / 'outside.json').write_text('{"foo": true}')
    (folder / 'manifest.json').write_text(json.dumps({
        'load_demo': ['../outside.json'], 'templates': [],
    }))
    monkeypatch.setattr(server, 'DEMO_ROOT', folder)
    with pytest.raises(ValueError, match='inside demo'):
        load_demo_documents()


def test_http_demo_and_new_template_routes():
    server = ThreadingHTTPServer(('127.0.0.1', 0), AppHandler)
    server.daemon_threads = True
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for endpoint, data_field in [('/api/demo', 'documents'),
                                     ('/api/templates', 'templates')]:
            conn = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=10)
            conn.request('GET', endpoint)
            response = conn.getresponse()
            packet = json.loads(response.read())
            assert response.status == 200 and packet['ok']
            assert len(packet['result'][data_field]) > 17
            conn.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_http_hosted_mode_requires_expected_https_origin():
    class HostedHandler(AppHandler):
        public_hostname = 'example.onrender.com'

    server = ThreadingHTTPServer(('127.0.0.1', 0), HostedHandler)
    server.daemon_threads = True
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=15)
        host = {'Host': 'example.onrender.com'}
        connection.request('GET', '/healthz')
        response = connection.getresponse()
        assert response.status == 200
        response.read()
        connection.request('GET', '/api/meta', headers=host)
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read())['version'] == project_version()
        connection.request('GET', '/api/meta', headers={'Host': 'malicious.example'})
        response = connection.getresponse()
        assert response.status == 403
        response.read()
        request = {'text': '{"ok":true}'}
        headers = {**host, 'Content-Type': 'application/json'}
        connection.request('POST', '/api/format', json.dumps(request), headers=headers)
        response = connection.getresponse()
        assert response.status == 403  # Missing Origin is not accepted in hosted mode.
        response.read()
        connection.request('POST', '/api/format', json.dumps(request),
                           headers={**headers, 'Origin': 'https://malicious.example'})
        response = connection.getresponse()
        assert response.status == 403
        response.read()
        connection.request('POST', '/api/format', json.dumps(request),
                           headers={**headers, 'Origin': 'https://example.onrender.com'})
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read())['result']['text'].startswith('{')
        connection.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_http_hosted_optional_password():
    class HostedHandler(AppHandler):
        public_hostname = 'example.onrender.com'
        public_password = 'example-test-password'

    server = ThreadingHTTPServer(('127.0.0.1', 0), HostedHandler)
    server.daemon_threads = True
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=15)
        connection.request('GET', '/', headers={'Host': 'example.onrender.com'})
        response = connection.getresponse()
        assert response.status == 401
        assert response.getheader('WWW-Authenticate') is not None
        response.read()
        credential = base64.b64encode(b'demo:example-test-password').decode()
        connection.request('GET', '/', headers={
            'Host': 'example.onrender.com', 'Authorization': f'Basic {credential}',
        })
        response = connection.getresponse()
        assert response.status == 200
        assert b'Contract validation' in response.read()
        connection.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_execution_and_ifc_templates_follow_current_schemas():
    """The workbench exposes updated contract examples, not legacy payload shapes."""
    from backbone_contracts.validation.schema_validator import SchemaValidator
    validator = SchemaValidator()
    templates = {entry['id']: entry for entry in load_demo_templates()['templates']}
    expected = {
        'task_ifc_targets': 'task.schema.json',
        'state_task_ready': 'robot_state.schema.json',
        'feedback_start_ack': 'feedback.schema.json',
        'feedback_running': 'feedback.schema.json',
        'feedback_task_rejected': 'feedback.schema.json',
    }
    for identity, schema in expected.items():
        assert identity in templates
        data = json.loads(templates[identity]['text'])
        assert validator.check(data, schema).valid, identity
    assert 'last_command' not in json.loads(templates['state_task_ready']['text'])
    assert json.loads(templates['feedback_start_ack']['text'])['data']['status'] == 'ACCEPTED'
    assert json.loads(templates['task_ifc_targets']['text'])['targets'][0]['element_ref']['model_ref'] == 'LAB_BIM'
