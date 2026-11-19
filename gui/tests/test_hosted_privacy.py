"""Hosted workbench discloses remote processing; localhost remains unchanged."""
from __future__ import annotations

import http.client
from pathlib import Path
from threading import Thread
import json

from gui.server import AppHandler, ThreadingHTTPServer


def _get(path: str, handler: type[AppHandler], headers: dict[str, str] | None = None):
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    server.daemon_threads = True
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=10)
        connection.request('GET', path, headers=headers or {})
        response = connection.getresponse()
        status, body = response.status, response.read()
        connection.close()
        return status, body
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_metadata_disables_hosted_notice():
    status, body = _get('/api/meta', AppHandler)
    assert status == 200
    assert json.loads(body)['hosted_mode'] is False


def test_hosted_metadata_enables_hosted_notice():
    class HostedHandler(AppHandler):
        public_hostname = 'example.onrender.com'

    status, body = _get('/api/meta', HostedHandler,
                        headers={'Host': 'example.onrender.com'})
    assert status == 200
    assert json.loads(body)['hosted_mode'] is True


def test_hosted_notice_and_consent_exist_in_frontend():
    root = Path(__file__).resolve().parents[1] / 'static'
    html = (root / 'index.html').read_text(encoding='utf-8')
    js = (root / 'app.js').read_text(encoding='utf-8')
    assert 'id="hosted-privacy-note"' in html
    assert 'id="hosted-privacy-note" class="hosted-privacy-note" hidden' in html
    assert "$('hosted-privacy-note').hidden=!meta.hosted_mode" in js
    assert 'function allowHostedProcessing()' in js
    assert 'if(!allowHostedProcessing())throw' in js
    assert 'if(!allowHostedProcessing()){showNotice' in js


def test_format_parse_error_is_not_reported_as_busy():
    server = ThreadingHTTPServer(('127.0.0.1', 0), AppHandler)
    server.daemon_threads = True
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=10)
        connection.request('POST', '/api/format', body=json.dumps({'text': '{bad json'}),
                           headers={'Content-Type': 'application/json'})
        response = connection.getresponse()
        payload = json.loads(response.read())
        assert response.status == 400
        assert payload['code'] == 'JSON_PARSE_ERROR'
        connection.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_hosted_capacity_reports_server_busy():
    from gui.server import HOSTED_REQUEST_SLOTS

    class HostedHandler(AppHandler):
        public_hostname = 'example.onrender.com'

    # Exhaust the hosted slots without issuing expensive contract checks.
    acquired = [HOSTED_REQUEST_SLOTS.acquire(blocking=False) for _ in range(4)]
    assert all(acquired)
    try:
        server = ThreadingHTTPServer(('127.0.0.1', 0), HostedHandler)
        server.daemon_threads = True
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            connection = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=10)
            connection.request('POST', '/api/format', body=json.dumps({'text': '{}'}),
                               headers={'Content-Type': 'application/json',
                                        'Host': 'example.onrender.com',
                                        'Origin': 'https://example.onrender.com'})
            response = connection.getresponse()
            payload = json.loads(response.read())
            assert response.status == 429
            assert payload['code'] == 'SERVER_BUSY'
            connection.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
    finally:
        for held in acquired:
            if held:
                HOSTED_REQUEST_SLOTS.release()


def test_validation_cancel_and_explorer_controls_are_available():
    root = Path(__file__).resolve().parents[1] / 'static'
    html = (root / 'index.html').read_text(encoding='utf-8')
    app = (root / 'app.js').read_text(encoding='utf-8')
    dependencies = (root / 'dependencies.js').read_text(encoding='utf-8')
    styles = (root / 'styles.css').read_text(encoding='utf-8')
    assert 'id="cancel-validate"' in html
    assert 'function cancelValidation()' in app
    assert 'SERVER_BUSY' in app and 'CANCELLED' in app
    assert 'depEnablePan' in dependencies and 'depZoom' in dependencies
    assert '.dep-graph-viewport' in styles and '.dep-file-tray{flex-wrap:wrap' in styles


def test_validation_report_navigation_and_refresh_recovery_exist():
    root = Path(__file__).resolve().parents[1] / 'static'
    app = (root / 'app.js').read_text(encoding='utf-8')
    dependencies = (root / 'dependencies.js').read_text(encoding='utf-8')
    styles = (root / 'styles.css').read_text(encoding='utf-8')
    assert 'function openReportDocument(id)' in app
    assert 'reportFileLink(item.id,item.path' in app
    assert 'reportFileLink(target.id,target.path)' in app
    assert "setEditorMode('text');selectDoc(id);switchTab('editor')" in app
    assert "if(err.code!=='SERVER_BUSY'||attempt===2)throw err" in dependencies
    assert 'if(depState.error&&depState.report)' in dependencies
    assert 'depState.report=report;depState.error=' in dependencies
    assert '.report-file-link:focus-visible' in styles
