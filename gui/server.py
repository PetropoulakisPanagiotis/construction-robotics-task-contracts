"""Stdlib HTTP adapter for the offline Backbone GUI.

Local by default; explicit hosted mode supports a trusted HTTPS reverse proxy.
Never accepts a user-supplied filesystem path or dispatches robot commands.
"""
from __future__ import annotations

import argparse
import base64
import hmac
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
import stat
import sys
from threading import BoundedSemaphore
from urllib.parse import parse_qs, urlsplit
from zipfile import BadZipFile, ZipFile

import yaml

# Run directly from a checkout, or with backbone-contracts installed.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / 'src' / 'transport_schema'))

from backbone_contracts.storage.json_codec import strict_json_value_loads
from backbone_contracts.yaml_loader import NoDuplicateSafeLoader
from gui.registry import registry_listing, registry_revision, register_workspace_revision
from gui.configuration import list_configurations, read_configuration, validate_configuration, replace_configuration
from gui.services import (
    api_meta, check_command, evaluate_task, guess_kind, reference_workspace, resolve_document,
    validate_document, validate_workspace, validate_asset_bundle, MAX_DOCUMENTS, MAX_DOCUMENT_CHARS,
)


ROOT = Path(__file__).parent / 'static'
DEMO_ROOT = PROJECT_ROOT / 'src' / 'transport_schema' / 'demo'
MAX_BODY = 16_000_000
MAX_ARCHIVE_BYTES = 11_000_000
MAX_TOTAL_UNCOMPRESSED = 20_000_000
HOSTED_REQUEST_SLOTS = BoundedSemaphore(4)
ALLOW_STATIC = {'/': ('index.html', 'text/html; charset=utf-8'),
                '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
                '/dependencies.js': ('dependencies.js', 'text/javascript; charset=utf-8'),
                '/styles.css': ('styles.css', 'text/css; charset=utf-8')}


def _safe_text(raw: bytes) -> str:
    return raw.decode('utf-8-sig')


def _expand_file(name: str, text: str) -> list[dict]:
    if len(text) > MAX_DOCUMENT_CHARS:
        raise ValueError(f'{name}: document exceeds the 1 MB editor limit')
    if name.lower().endswith(('.yaml', '.yml')):
        if not ('resolution' in name.lower() or 'policy' in name.lower()):
            raise ValueError('YAML import is limited to resolution policies/rules')
        value = yaml.load(text, Loader=NoDuplicateSafeLoader)
        if not isinstance(value, dict):
            raise ValueError('Resolution YAML root must be an object')
        text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    else:
        # Strict parser rejects duplicate keys and nonfinite/overflow numbers.
        try:
            value = strict_json_value_loads(text)
        except ValueError:
            return [{'path': name, 'kind': 'auto', 'text': text}]
    if isinstance(value, dict) and value.get('format') == 'backbone-gui-workspace-v1':
        records = value.get('documents')
        if not isinstance(records, list) or len(records) > MAX_DOCUMENTS:
            raise ValueError('Invalid GUI workspace file')
        imported = []
        for row in records:
            if not isinstance(row, dict) or not all(isinstance(row.get(k), str)
                    for k in ('path', 'kind', 'text')):
                raise ValueError('Workspace records must contain path, kind and text')
            if len(row['text']) > MAX_DOCUMENT_CHARS:
                raise ValueError('Imported workspace record too large')
            imported.append({'path': row['path'], 'kind': row['kind'], 'text': row['text']})
        return imported
    if isinstance(value, list):
        if not value:
            return [{'path': name, 'kind': 'other', 'text': text}]
        return [{'path': f'{name}#{i + 1}', 'kind': guess_kind(item, name),
                 'text': json.dumps(item, ensure_ascii=False, indent=2, allow_nan=False)}
                for i, item in enumerate(value)]
    return [{'path': name, 'kind': guess_kind(value, name), 'text': text}]


def import_payload(request: dict) -> dict:
    filename = request.get('filename')
    if not isinstance(filename, str) or not filename or len(filename) > 500:
        raise ValueError('Filename required')
    if filename.lower().endswith('.zip'):
        encoded = request.get('data_base64')
        if not isinstance(encoded, str) or len(encoded) > MAX_ARCHIVE_BYTES * 2:
            raise ValueError('Archive content missing or too large')
        try:
            contents = base64.b64decode(encoded, validate=True)
        except (ValueError, base64.binascii.Error) as exc:
            raise ValueError('Invalid base64 archive') from exc
        if len(contents) > MAX_ARCHIVE_BYTES:
            raise ValueError('Archive too large')
        documents = []
        skipped = 0
        total = 0
        try:
            with ZipFile(BytesIO(contents)) as archive:
                members = archive.infolist()
                if len(members) > 2500:
                    raise ValueError('Too many ZIP members')
                for member in members:
                    name = member.filename
                    suffix = Path(name).suffix.lower()
                    if member.is_dir() or suffix not in ('.json', '.yaml', '.yml'):
                        skipped += 1
                        continue
                    parts = Path(name).parts
                    if (name.startswith('/') or '..' in parts or '\\' in name or
                            any(part in ('schema', 'schemas', '__MACOSX', 'tests', 'dist') for part in parts) or
                            name.endswith('.schema.json')):
                        skipped += 1
                        continue
                    if suffix in ('.yaml', '.yml') and not ('resolution_' in name or 'policy_selection' in name):
                        skipped += 1
                        continue
                    if member.file_size > MAX_DOCUMENT_CHARS or member.compress_size == 0 and member.file_size > 0:
                        skipped += 1
                        continue
                    total += member.file_size
                    if total > MAX_TOTAL_UNCOMPRESSED:
                        raise ValueError('ZIP expands beyond import size limit')
                    if member.file_size > member.compress_size * 250 + 1024:
                        skipped += 1
                        continue
                    if len(documents) >= MAX_DOCUMENTS:
                        raise ValueError('ZIP contains too many JSON instances')
                    text = _safe_text(archive.read(member))
                    try:
                        documents.extend(_expand_file(name, text))
                    except (ValueError, TypeError, yaml.YAMLError):
                        skipped += 1
                    if len(documents) > MAX_DOCUMENTS:
                        raise ValueError('ZIP expands to too many JSON instances')
        except BadZipFile as exc:
            raise ValueError('Invalid ZIP archive') from exc
        return {'documents': documents, 'skipped': skipped,
                'message': 'Loaded instance files only; packaged JSON Schemas remain authoritative.'}
    text = request.get('text')
    if not isinstance(text, str):
        raise ValueError('Text required for JSON/YAML import')
    return {'documents': _expand_file(filename, text), 'skipped': 0}



def check_asset_zip(request: dict) -> dict:
    """Inspect only explicitly uploaded asset files inside an ephemeral ZIP root."""
    encoded = request.get('data_base64')
    if not isinstance(encoded, str) or len(encoded) > MAX_ARCHIVE_BYTES * 2:
        raise ValueError('Upload an asset ZIP within the size limit')
    try:
        content = base64.b64decode(encoded, validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise ValueError('Invalid asset ZIP encoding') from exc
    if len(content) > MAX_ARCHIVE_BYTES:
        raise ValueError('Asset ZIP is too large')
    try:
        with ZipFile(BytesIO(content)) as archive, TemporaryDirectory(prefix='backbone_asset_check_') as tmp:
            members = archive.infolist()
            if len(members) > 2500:
                raise ValueError('Too many asset ZIP entries')
            root = Path(tmp)
            total = 0
            for member in members:
                if member.is_dir():
                    continue
                name = member.filename
                parts = PurePosixPath(name).parts
                mode = member.external_attr >> 16
                if (not name.startswith('assets/') or len(parts) < 3 or
                        any(part in ('', '.', '..') for part in name.split('/')) or
                        '\\' in name or ':' in name or
                        stat.S_IFMT(mode) not in (0, stat.S_IFREG)):
                    raise ValueError('Asset ZIP entries must be regular files under assets/ without traversal')
                if (member.file_size > MAX_TOTAL_UNCOMPRESSED or
                        member.file_size > member.compress_size * 250 + 1024):
                    raise ValueError('Asset ZIP entry exceeds size/expansion limits')
                total += member.file_size
                if total > MAX_TOTAL_UNCOMPRESSED:
                    raise ValueError('Asset ZIP expands beyond size limit')
                destination = root.joinpath(*parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    raise ValueError(f'Duplicate asset ZIP entry: {name}')
                destination.write_bytes(archive.read(member))
            return validate_asset_bundle(request.get('documents'), root)
    except BadZipFile as exc:
        raise ValueError('Invalid asset ZIP') from exc

def _demo_manifest() -> dict:
    """Read the locally curated demo catalog; do not change Backbone registries."""
    DEMO_ROOT.mkdir(parents=True, exist_ok=True)
    manifest_file = DEMO_ROOT / 'manifest.json'
    if not manifest_file.is_file():
        blank = DEMO_ROOT / '_empty.json'
        if not blank.is_file():
            blank.write_text('{}\n', encoding='utf-8')
        return {'load_demo': ['_empty.json'], 'templates': [{
            'id': 'blank', 'kind': 'other', 'path': '_empty.json', 'title': 'Blank JSON',
            'group': 'Advanced · blank draft', 'filename': 'new_contract.json',
            'description': 'Demo manifest missing. This is an empty, schema-invalid draft.',
        }], 'message': 'Demo catalog missing; created or retained blank _empty.json draft.'}
    manifest = strict_json_value_loads(manifest_file.read_text(encoding='utf-8'))
    if not isinstance(manifest, dict) or not isinstance(manifest.get('load_demo'), list) or not isinstance(manifest.get('templates'), list):
        raise ValueError('demo/manifest.json must declare load_demo and templates arrays')
    return manifest


def _demo_file(name: str) -> Path:
    """Only read files inside the fixed demonstration folder."""
    if not isinstance(name, str) or not name or not name.endswith('.json') or name.startswith('/'):
        raise ValueError('Invalid demo JSON filename')
    target = (DEMO_ROOT / name).resolve()
    if not target.is_relative_to(DEMO_ROOT.resolve()) or not target.is_file():
        raise ValueError('Demo JSON path must name an existing file inside demo/')
    return target


def load_demo_documents() -> dict:
    manifest = _demo_manifest()
    names = manifest['load_demo']
    if len(names) > MAX_DOCUMENTS or len(names) != len(set(names)):
        raise ValueError('Demo manifest has too many or duplicate files')
    documents = []
    for name in names:
        documents.extend(_expand_file(name, _demo_file(name).read_text(encoding='utf-8')))
    return {'documents': documents, 'skipped': 0,
            'message': manifest.get('message', 'Loaded illustrative demo files; no runtime admission.')}


def load_demo_templates() -> dict:
    manifest = _demo_manifest()
    entries = manifest['templates']
    if len(entries) > MAX_DOCUMENTS:
        raise ValueError('Too many demo templates')
    templates = []
    for item in entries:
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str)
                for k in ('id', 'kind', 'path', 'title', 'group', 'filename')):
            raise ValueError('Invalid demo template entry')
        if item['kind'] not in api_meta()['kinds']:
            raise ValueError(f"Unsupported demo template kind {item['kind']}")
        text = _demo_file(item['path']).read_text(encoding='utf-8')
        strict_json_value_loads(text)
        templates.append({**item, 'text': text})
    return {'templates': templates, 'message': manifest.get('message', '')}


class AppHandler(BaseHTTPRequestHandler):
    server_version = 'BackboneGUI/1.0'
    public_hostname: str | None = None
    public_password: str | None = None
    local_registry_root: Path | None = None
    allow_config_overwrite: bool = False

    def log_message(self, format: str, *args: object) -> None:
        # Log requests only, never document bodies or secret review data.
        super().log_message(format, *args)

    def _host_allowed(self) -> bool:
        host = self.headers.get('Host', '').lower()
        origin = self.headers.get('Origin')
        if self.public_hostname is not None:
            if host not in (self.public_hostname, f'{self.public_hostname}:443'):
                return False
            expected = f'https://{self.public_hostname}'
            return origin == expected if self.command == 'POST' else origin in (None, expected)
        if host.split(':')[0] not in ('127.0.0.1', 'localhost'):
            return False
        if origin:
            base = urlsplit(origin)
            return base.scheme == 'http' and base.hostname in ('127.0.0.1', 'localhost')
        return True

    def _authorized(self) -> bool:
        if self.public_hostname is None or not self.public_password:
            return True
        header = self.headers.get('Authorization', '')
        if not header.startswith('Basic '):
            return False
        try:
            credentials = base64.b64decode(header[6:], validate=True).decode('utf-8')
        except (ValueError, UnicodeError, base64.binascii.Error):
            return False
        return hmac.compare_digest(credentials, f'demo:{self.public_password}')

    def _access_allowed(self) -> bool:
        if not self._host_allowed():
            self._json(403, {'error': 'Host or Origin not allowed'})
            return False
        if not self._authorized():
            self._json(401, {'error': 'Workbench authentication required'})
            return False
        return True

    def _json(self, status: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        if status == 401:
            self.send_header('WWW-Authenticate', 'Basic realm="Backbone Workbench"')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'none'")
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == '/healthz':
            self._json(200, {'ok': True})
            return
        if not self._access_allowed():
            return
        path = self.path.split('?', 1)[0]
        if path in ('/api/configurations', '/api/configuration'):
            try:
                if path == '/api/configurations':
                    result = list_configurations()
                else:
                    params = parse_qs(urlsplit(self.path).query, strict_parsing=True)
                    if set(params) != {'path'} or len(params['path']) != 1:
                        raise ValueError('Exactly one configuration path is required')
                    result = read_configuration(params['path'][0])
                self._json(200, {'ok': True, 'result': result})
            except (ValueError, OSError) as exc:
                self._json(400, {'ok': False, 'code': 'CONFIG_LOOKUP_FAILED', 'error': str(exc)})
            return
        if path in ('/api/registry', '/api/registry/revision'):
            try:
                if path == '/api/registry':
                    result = registry_listing(self.local_registry_root)
                else:
                    params = parse_qs(urlsplit(self.path).query, strict_parsing=True)
                    if set(params) != {'source', 'kind', 'identity', 'revision'} or any(len(v) != 1 for v in params.values()):
                        raise ValueError('Exact registry source, family, identity and revision required')
                    result = registry_revision(*(params[key][0] for key in ('source', 'kind', 'identity', 'revision')),
                                               self.local_registry_root)
                self._json(200, {'ok': True, 'result': result})
            except (ValueError, OSError, KeyError) as exc:
                self._json(400, {'ok': False, 'code': 'REGISTRY_LOOKUP_FAILED', 'error': str(exc)})
            return
        if path == '/api/meta':
            metadata = api_meta()
            metadata['hosted_mode'] = self.public_hostname is not None
            metadata['local_config_overwrite'] = self.public_hostname is None and self.allow_config_overwrite
            self._json(200, metadata)
            return
        if path in ('/api/demo', '/api/templates'):
            try:
                result = load_demo_documents() if path == '/api/demo' else load_demo_templates()
                self._json(200, {'ok': True, 'result': result})
            except (ValueError, OSError, TypeError) as exc:
                self._json(400, {'ok': False, 'error': str(exc)})
            return
        if path not in ALLOW_STATIC:
            self._json(404, {'error': 'Unknown resource'})
            return
        filename, mime = ALLOW_STATIC[path]
        data = (ROOT / filename).read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; connect-src 'self'; img-src 'self' data:; "
                         "style-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        if not self._access_allowed():
            return
        if self.public_hostname is not None:
            if not HOSTED_REQUEST_SLOTS.acquire(blocking=False):
                self._json(429, {'ok': False, 'code': 'SERVER_BUSY',
                                 'error': 'Workbench is busy; retry shortly'})
                return
            try:
                self._handle_post()
            finally:
                HOSTED_REQUEST_SLOTS.release()
        else:
            self._handle_post()

    def _handle_post(self) -> None:
        if self.path not in ('/api/import', '/api/validate', '/api/references', '/api/resolve', '/api/evaluate', '/api/format', '/api/check-command', '/api/check-assets', '/api/registry/register', '/api/configuration/validate', '/api/configuration/write'):
            self._json(404, {'error': 'Unknown API endpoint'})
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length <= 0 or length > MAX_BODY:
                raise ValueError('Request body missing or too large')
            if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                raise ValueError('Content-Type must be application/json')
            try:
                body = strict_json_value_loads(_safe_text(self.rfile.read(length)))
            except ValueError as exc:
                self._json(400, {'ok': False, 'code': 'JSON_PARSE_ERROR', 'error': str(exc)})
                return
            if not isinstance(body, dict):
                raise ValueError('Request must be a JSON object')
            if self.path == '/api/configuration/write':
                if self.public_hostname is not None or not self.allow_config_overwrite:
                    self._json(403, {'ok': False, 'code': 'CONFIG_READ_ONLY',
                                     'error': 'Overwriting packaged YAML requires an explicitly enabled local server'})
                    return
                result = replace_configuration(body.get('path'), body.get('text'),
                                               body.get('expected_sha256'), enabled=True)
            elif self.path == '/api/configuration/validate':
                result = validate_configuration(body.get('path'), body.get('text'))
            elif self.path == '/api/registry/register':
                if self.public_hostname is not None or self.local_registry_root is None:
                    self._json(403, {'ok': False, 'code': 'REGISTRY_READ_ONLY',
                                     'error': 'Registry writes are available only with --registry-root in local mode'})
                    return
                result = register_workspace_revision(body.get('documents'), body.get('file_id'),
                                                    self.local_registry_root)
            elif self.path == '/api/import':
                result = import_payload(body)
            elif self.path == '/api/format':
                raw = body.get('text')
                if not isinstance(raw, str) or len(raw) > MAX_DOCUMENT_CHARS:
                    raise ValueError('Invalid or excessive JSON text')
                try:
                    parsed = strict_json_value_loads(raw)
                except ValueError as exc:
                    self._json(400, {'ok': False, 'code': 'JSON_PARSE_ERROR', 'error': str(exc)})
                    return
                result = {'text': json.dumps(parsed, ensure_ascii=False, indent=2, allow_nan=False) + '\n'}
            elif self.path == '/api/validate':
                if 'file_id' in body:
                    result = validate_document(body.get('documents'), body['file_id'])
                else:
                    result = validate_workspace(body.get('documents'))
            elif self.path == '/api/references':
                result = reference_workspace(body.get('documents'))
            elif self.path == '/api/resolve':
                result = resolve_document(body.get('documents'), body.get('file_id'),
                                          mode=body.get('mode', 'ASSISTED'),
                                          include_optional=body.get('include_optional', False))
            elif self.path == '/api/check-assets':
                result = check_asset_zip(body)
            elif self.path == '/api/check-command':
                result = check_command(body.get('documents'), body.get('file_id'),
                                       current_state=body.get('current_state'),
                                       now=body.get('now'), max_age_s=body.get('max_age_s'),
                                       robot_state_id=body.get('robot_state_id'),
                                       max_state_age_s=body.get('max_state_age_s', 5.0))
            else:
                result = evaluate_task(body.get('documents'), body.get('file_id'),
                                       execution_id=body.get('execution_id'),
                                       started_at=body.get('started_at'),
                                       evaluated_at=body.get('evaluated_at'),
                                       max_feedback_age_s=body.get('max_feedback_age_s'))
            self._json(200, {'ok': True, 'result': result})
        except PermissionError as exc:
            self._json(403, {'ok': False, 'code': 'CONFIG_READ_ONLY', 'error': str(exc)})
        except FileExistsError as exc:
            if self.path == '/api/configuration/write':
                self._json(409, {'ok': False, 'code': 'CONFIG_CHANGED', 'error': str(exc)})
                return
            self._json(409, {'ok': False, 'code': 'REVISION_CONFLICT',
                             'error': 'Immutable registry identity/revision already exists; create a new revision'})
        except (ValueError, TypeError, KeyError, yaml.YAMLError) as exc:
            self._json(400, {'ok': False, 'code': 'INVALID_REQUEST', 'error': str(exc)})
        except Exception:
            # No tracebacks or file paths in the browser; server logs stack for debugging.
            import traceback
            traceback.print_exc()
            self._json(500, {'ok': False, 'code': 'SERVER_ERROR',
                             'error': 'Internal error (see local server console)'})


def main() -> None:
    parser = argparse.ArgumentParser(description='Offline Backbone JSON validation workbench')
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--hosted', action='store_true',
                        help='Serve through an HTTPS proxy (e.g., Render); localhost is the default')
    parser.add_argument('--allow-config-overwrite', action='store_true',
                        help='Local only: enable explicit overwrite of allowlisted packaged YAML files')
    parser.add_argument('--registry-root', type=Path,
                        help='Local-only offline immutable registry directory (explicit operator configuration)')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('Port must be between 1024 and 65535')
    handler = AppHandler
    address = '127.0.0.1'
    if args.hosted and args.allow_config_overwrite:
        parser.error('--allow-config-overwrite cannot be used in hosted mode')
    if args.hosted and args.registry_root is not None:
        parser.error('--registry-root is local-only; hosted registries are read-only samples')
    if args.registry_root is not None:
        if args.registry_root.is_symlink():
            parser.error('Registry root cannot be a symlink')
        root = args.registry_root.expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)

        class LocalRegistryHandler(AppHandler):
            local_registry_root = root

        handler = LocalRegistryHandler
    if args.allow_config_overwrite:
        class LocalConfigHandler(handler):
            allow_config_overwrite = True
        handler = LocalConfigHandler
    if args.hosted:
        hostname = os.environ.get('GUI_PUBLIC_HOSTNAME') or os.environ.get('RENDER_EXTERNAL_HOSTNAME', '')
        if not re.fullmatch(r'[a-z0-9][a-z0-9.-]*[a-z0-9]', hostname) or '.' not in hostname:
            parser.error('--hosted requires GUI_PUBLIC_HOSTNAME or RENDER_EXTERNAL_HOSTNAME (DNS name only)')
        password = os.environ.get('GUI_WORKBENCH_PASSWORD') or None

        class HostedHandler(AppHandler):
            public_hostname = hostname
            public_password = password

        handler = HostedHandler
        address = '0.0.0.0'
    server = ThreadingHTTPServer((address, args.port), handler)
    server.daemon_threads = True
    mode = f'https://{handler.public_hostname}/ (offline evaluation)' if args.hosted else f'http://127.0.0.1:{args.port}/ (local only)'
    print(f'Backbone GUI: {mode}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
