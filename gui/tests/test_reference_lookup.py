"""Dependency graph lookup should not require full workspace validation."""
from __future__ import annotations

from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread
import json

from gui.server import AppHandler
from gui.services import reference_workspace


def _documents():
    return [
        {'id': 'task', 'path': 'task.json', 'kind': 'task',
         'text': json.dumps({'task_id': 'task_01', 'task_revision': 1,
                             'robot_id': 'robot_01'})},
        {'id': 'robot', 'path': 'robot.json', 'kind': 'robot_profile',
         'text': json.dumps({'robot_id': 'robot_01', 'profile_revision': 'r1'})},
    ]


def test_reference_lookup_returns_links_without_validation_decisions():
    result = reference_workspace(_documents())
    assert 'summary' not in result and 'documents' not in result
    assert any(link['source'] == 'task' and link['target'] == 'robot' and
               link['status'] == 'CONTEXTUAL' for link in result['links'])


def test_reference_lookup_http_endpoint():
    server = ThreadingHTTPServer(('127.0.0.1', 0), AppHandler)
    server.daemon_threads = True
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        connection = HTTPConnection('127.0.0.1', server.server_address[1], timeout=10)
        connection.request('POST', '/api/references',
                           json.dumps({'documents': _documents()}),
                           headers={'Content-Type': 'application/json'})
        response = connection.getresponse()
        result = json.loads(response.read())
        assert response.status == 200 and result['ok']
        assert result['result']['links'][0]['target'] == 'robot'
        connection.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
