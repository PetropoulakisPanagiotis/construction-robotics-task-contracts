"""Actionable, read-only source diagnostics and temporary asset availability checks."""
from __future__ import annotations

import base64
from io import BytesIO
import json
from zipfile import ZipFile

import pytest

from gui.server import check_asset_zip, load_demo_documents
from gui.services import reference_workspace, resolve_document


def _docs():
    return [{'id': f'doc-{i}', **doc} for i, doc in
            enumerate(load_demo_documents()['documents'])]


def _zip(entries: dict[str, bytes]) -> str:
    data = BytesIO()
    with ZipFile(data, 'w') as archive:
        for path, content in entries.items():
            archive.writestr(path, content)
    return base64.b64encode(data.getvalue()).decode('ascii')


def test_missing_revision_shows_candidates_but_never_resolves_them():
    docs = [
        {'id': 'robot', 'path': 'robot.json', 'kind': 'robot_profile',
         'text': json.dumps({'robot_id': 'husky_01', 'profile_revision': 'r1'})},
        {'id': 'state', 'path': 'state.json', 'kind': 'robot_state',
         'text': json.dumps({'robot_id': 'husky_01', 'profile_revision': 'r2'})},
    ]
    links = reference_workspace(docs)['links']
    link = next(item for item in links if item['source'] == 'state')
    assert link['status'] == 'MISSING'
    assert link['identity'] == {'robot_id': 'husky_01', 'profile_revision': 'r2'}
    assert link['target'] is None
    assert link['candidates'] == [{'id': 'robot', 'path': 'robot.json',
                                   'identity': {'robot_id': 'husky_01', 'profile_revision': 'r1'},
                                   'exact': False}]


def test_resolution_reports_approved_sources_without_fabricating_one():
    docs = _docs()
    profile = next(item for item in docs if item['kind'] == 'robot_profile')
    result = resolve_document(docs, profile['id'])
    assert result['source_options'] == []
    assert result['applied'] is False


def test_asset_presence_checks_supplied_zip_only_and_keeps_unknown():
    docs = _docs()
    uri = 'assets/maps/lab/map.yaml'
    result = check_asset_zip({'documents': docs, 'data_base64': _zip({uri: b'image: map.png\n'})})
    by_uri = {asset['uri']: asset['status'] for asset in result['assets']}
    assert by_uri[uri] == 'PRESENT'
    assert by_uri['assets/maps/lab/map.pcd'] == 'MISSING'
    assert result['assessment']['decision'] == 'REVIEW_REQUIRED'
    assert result['scope'] == 'UPLOADED_ASSET_PRESENCE_ONLY_NOT_REGISTRATION'
    assert 'not' in result['warning'].lower()


def test_asset_zip_rejects_traversal_and_unrelated_paths():
    docs = _docs()
    for path in ('assets/../outside.txt', 'not_assets/map.yaml', 'assets/foo/../../bad'):
        with pytest.raises(ValueError, match='Asset ZIP entries'):
            check_asset_zip({'documents': docs, 'data_base64': _zip({path: b'x'})})


def test_asset_presence_http_endpoint_does_not_require_server_storage():
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    from threading import Thread
    from gui.server import AppHandler

    server = ThreadingHTTPServer(('127.0.0.1', 0), AppHandler)
    server.daemon_threads = True
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        request = {'documents': _docs(),
                   'data_base64': _zip({'assets/maps/lab/map.yaml': b'image: map.png\n'})}
        conn = HTTPConnection('127.0.0.1', server.server_address[1], timeout=15)
        conn.request('POST', '/api/check-assets', json.dumps(request),
                     headers={'Content-Type': 'application/json'})
        response = conn.getresponse()
        result = json.loads(response.read())
        conn.close()
        assert response.status == 200
        assert result['ok'] is True
        assert any(a['status'] == 'PRESENT' for a in result['result']['assets'])
        assert any(a['status'] == 'MISSING' for a in result['result']['assets'])
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
