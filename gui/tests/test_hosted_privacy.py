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
