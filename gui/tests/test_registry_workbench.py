"""Offline registry browsing is explicit, immutable and hosted read-only."""
from __future__ import annotations

from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode
import json

import pytest

from gui.registry import registry_listing, registry_revision, register_workspace_revision
from gui.server import AppHandler, load_demo_documents


def _workspace():
    documents = [document for document in load_demo_documents()['documents']
                 if document['kind'] in ('robot_profile', 'capabilities', 'operating_context', 'environment_resource')]
    for number, document in enumerate(documents):
        document['id'] = f'document-{number}'
    return documents


def test_sample_registry_has_canonical_immutable_records():
    listing = registry_listing(None)
    assert not listing['local_enabled']
    assert len(listing['entries']) >= 10
    entry = next(item for item in listing['entries'] if item['kind'] == 'robot_profile')
    record = registry_revision(entry['source'], entry['kind'], entry['identity'], entry['revision'], None)
    assert record['document']['robot_id'] == entry['identity']
    assert record['status'] == 'READ_ONLY_SAMPLE'
    with pytest.raises(ValueError, match='unavailable'):
        registry_revision('local', entry['kind'], entry['identity'], entry['revision'], None)
    with pytest.raises(ValueError):
        registry_revision('sample', entry['kind'], '../etc', entry['revision'], None)


def test_local_registry_requires_valid_candidate_and_immutable_revision(tmp_path):
    documents = _workspace()
    profile = next(document for document in documents if document['kind'] == 'robot_profile')
    with pytest.raises(PermissionError):
        register_workspace_revision(documents, profile['id'], None)
    first = register_workspace_revision(documents, profile['id'], tmp_path)
    assert first['status'] == 'REGISTERED_OFFLINE_ONLY'
    entry = registry_revision('local', first['contract_type'], first['identity'], first['revision'], tmp_path)
    assert entry['document']['profile_revision'] == first['revision']
    with pytest.raises(FileExistsError):
        register_workspace_revision(documents, profile['id'], tmp_path)
    edited = json.loads(profile['text'])
    edited['schema_version'] = False
    profile['text'] = json.dumps(edited)
    with pytest.raises(ValueError, match='Registration blocked.*REJECTED'):
        register_workspace_revision(documents, profile['id'], tmp_path)
    assert len(registry_listing(tmp_path)['entries']) == len(registry_listing(None)['entries']) + 1


def test_profile_without_required_companion_is_not_registered(tmp_path):
    profile = next(document for document in _workspace() if document['kind'] == 'robot_profile')
    with pytest.raises(ValueError, match='REVIEW_REQUIRED'):
        register_workspace_revision([profile], profile['id'], tmp_path)


def _request(server, method, path, body=None):
    conn = HTTPConnection('127.0.0.1', server.server_address[1], timeout=30)
    conn.request(method, path, None if body is None else json.dumps(body),
                 headers={'Content-Type': 'application/json'} if body is not None else {})
    response = conn.getresponse()
    status = response.status
    packet = json.loads(response.read())
    conn.close()
    return status, packet


def test_registry_http_routes_and_hosted_readonly(tmp_path):
    class LocalHandler(AppHandler):
        local_registry_root = tmp_path

    server = ThreadingHTTPServer(('127.0.0.1', 0), LocalHandler)
    server.daemon_threads = True
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, packet = _request(server, 'GET', '/api/registry')
        assert status == 200 and packet['result']['local_enabled']
        entry = packet['result']['entries'][0]
        query = urlencode({key: entry[key] for key in ('source', 'kind', 'identity', 'revision')})
        status, packet = _request(server, 'GET', '/api/registry/revision?' + query)
        assert status == 200 and packet['result']['status'] == 'READ_ONLY_SAMPLE'
        documents = _workspace()
        profile = next(document for document in documents if document['kind'] == 'robot_profile')
        status, packet = _request(server, 'POST', '/api/registry/register',
                                  {'documents': documents, 'file_id': profile['id']})
        assert status == 200 and packet['result']['status'] == 'REGISTERED_OFFLINE_ONLY'
        assert 'path' not in packet['result']
        status, packet = _request(server, 'POST', '/api/registry/register',
                                  {'documents': documents, 'file_id': profile['id']})
        assert status == 409 and packet['code'] == 'REVISION_CONFLICT'
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)

    server = ThreadingHTTPServer(('127.0.0.1', 0), AppHandler)
    server.daemon_threads = True
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, packet = _request(server, 'GET', '/api/registry')
        assert status == 200 and not packet['result']['local_enabled']
        status, packet = _request(server, 'POST', '/api/registry/register',
                                  {'documents': documents, 'file_id': profile['id']})
        assert status == 403 and packet['code'] == 'REGISTRY_READ_ONLY'
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_workspace_sidebar_registry_and_asset_controls_exist():
    root = Path(__file__).resolve().parents[1] / 'static'
    html = (root / 'index.html').read_text()
    js = (root / 'app.js').read_text()
    for text in ('data-source="workspace"', 'data-source="registry"', 'data-source="assets"',
                 'data-file-type="yaml"', 'id="registry-list"', 'id="register-selected"'):
        assert text in html
    for name in ('registryGet', 'openRegistryRevision', 'registerSelectedRevision', 'renderAssets', 'renderLists'):
        assert 'function ' + name in js
