"""YAML editor admission and local-versus-hosted save boundaries."""
from __future__ import annotations

from hashlib import sha256
import http.client
import json
from pathlib import Path
from threading import Thread

import pytest

from gui.configuration import (
    list_configurations, read_configuration, replace_configuration,
    validate_configuration,
)
from gui.server import AppHandler, ThreadingHTTPServer


ROOT = Path(__file__).resolve().parents[2] / 'src' / 'transport_schema'


def test_all_packaged_yaml_editor_entries_use_approved_loaders():
    items = list_configurations()['entries']
    assert len(items) >= 50
    assert {item['category'] for item in items} == {
        'resolution_rule', 'resolution_policy', 'resolution_selection',
        'mathematical_checks', 'validation_companions',
    }
    for item in items:
        source = read_configuration(item['path'])
        assert source['sha256'] == sha256(source['text'].encode('utf-8')).hexdigest()
        assert validate_configuration(item['path'], source['text'])['valid'] is True


def test_wrong_check_binding_and_missing_mandatory_checks_are_rejected():
    doc = read_configuration('validation_config/checks/robot_state.yaml')
    with pytest.raises(ValueError, match='UNKNOWN_CHECK'):
        validate_configuration(doc['path'], doc['text'].replace('QUATERNION_UNIT_NORM', 'UNKNOWN_CHECK'))
    with pytest.raises(ValueError, match='Mandatory mathematical-check binding'):
        validate_configuration(doc['path'], doc['text'].replace('localization_quaternion', 'renamed_binding'))


def test_local_file_overwrite_requires_opt_in_exact_checksum_and_valid_yaml(tmp_path):
    path = 'validation_config/checks/robot_state.yaml'
    original = ROOT / path
    dest = tmp_path / path
    dest.parent.mkdir(parents=True)
    dest.write_bytes(original.read_bytes())
    doc = read_configuration(path, tmp_path)
    updated = doc['text'].replace('max_future_skew_s: 2.0', 'max_future_skew_s: 1.0')

    with pytest.raises(PermissionError):
        replace_configuration(path, updated, doc['sha256'], root=tmp_path)
    with pytest.raises(FileExistsError):
        replace_configuration(path, updated, '0' * 64, root=tmp_path, enabled=True)
    with pytest.raises(ValueError):
        replace_configuration(path, updated.replace('QUATERNION_UNIT_NORM', 'UNKNOWN_CHECK'),
                              doc['sha256'], root=tmp_path, enabled=True)
    assert dest.read_text(encoding='utf-8') == doc['text']

    outcome = replace_configuration(path, updated, doc['sha256'], root=tmp_path, enabled=True)
    assert dest.read_text(encoding='utf-8') == updated
    assert outcome['sha256'] == sha256(updated.encode()).hexdigest()
    with pytest.raises(FileExistsError):
        replace_configuration(path, doc['text'], doc['sha256'], root=tmp_path, enabled=True)


def test_catalog_rejects_unlisted_and_symlink_configurations(tmp_path):
    with pytest.raises(ValueError):
        read_configuration('../../etc/passwd')
    with pytest.raises(ValueError):
        read_configuration('resolution/contracts/robot_state/manifest.yaml')
    target = tmp_path / 'some.yaml'
    target.write_text('value: yes\n')
    link = tmp_path / 'validation_config/checks/robot_state.yaml'
    link.parent.mkdir(parents=True)
    link.symlink_to(target)
    with pytest.raises(ValueError):
        read_configuration('validation_config/checks/robot_state.yaml', tmp_path)


def _request(handler, method, path, payload=None, headers=None):
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    server.daemon_threads = True
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=15)
        request_headers = headers or {}
        if payload is not None:
            request_headers['Content-Type'] = 'application/json'
        connection.request(method, path, body=json.dumps(payload) if payload is not None else None,
                           headers=request_headers)
        response = connection.getresponse()
        result = response.status, json.loads(response.read())
        connection.close()
        return result
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_hosted_disables_yaml_overwrite_and_metadata_option():
    class Hosted(AppHandler):
        public_hostname = 'example.onrender.com'
        allow_config_overwrite = True  # Even an incorrectly configured hosted handler is read-only.

    headers = {'Host': 'example.onrender.com', 'Origin': 'https://example.onrender.com'}
    code, meta = _request(Hosted, 'GET', '/api/meta', headers=headers)
    assert code == 200
    assert meta['hosted_mode'] is True
    assert meta['local_config_overwrite'] is False
    doc = read_configuration('validation_config/checks/robot_state.yaml')
    code, result = _request(Hosted, 'POST', '/api/configuration/write', {
        'path': doc['path'], 'text': doc['text'], 'expected_sha256': doc['sha256'],
    }, headers=headers)
    assert code == 403
    assert result['code'] == 'CONFIG_READ_ONLY'
    assert read_configuration(doc['path'])['sha256'] == doc['sha256']


def test_frontend_exposes_separate_yaml_panels_and_disabled_hosted_write():
    root = Path(__file__).resolve().parents[1] / 'static'
    html = (root / 'index.html').read_text(encoding='utf-8')
    js = (root / 'app.js').read_text(encoding='utf-8')
    assert 'data-source="resolution-config"' in html
    assert 'data-source="checks-config"' in html
    assert 'id="overwrite-local-config"' in html
    assert "!state.metadata?.local_config_overwrite" in js
    assert "if(configuration&&state.metadata?.hosted_mode)" in js


def test_local_configuration_http_catalog_and_validation():
    code, listing = _request(AppHandler, 'GET', '/api/configurations')
    assert code == 200
    assert any(item['category'] == 'mathematical_checks' for item in listing['result']['entries'])
    source = read_configuration('validation_config/checks/robot_state.yaml')
    code, result = _request(AppHandler, 'POST', '/api/configuration/validate', {
        'path': source['path'], 'text': source['text'],
    })
    assert code == 200
    assert result['result']['valid'] is True
    code, denied = _request(AppHandler, 'POST', '/api/configuration/write', {
        'path': source['path'], 'text': source['text'], 'expected_sha256': source['sha256'],
    })
    assert code == 403
    assert denied['code'] == 'CONFIG_READ_ONLY'
