"""Read-only demo catalog and operator-configured local revision registry.

Workspace imports remain drafts. Neither catalog is an active source of robot
state, authoritative hardware limits, task admission, or trusted evidence.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from backbone_contracts.storage.contract_catalog import ContractCatalog, CONTRACT_TYPES
from gui.services import parse_workspace, validate_document


SAMPLE_ROOT = Path(__file__).resolve().parents[1] / 'src' / 'transport_schema' / 'demo' / 'registry_catalog'
MAX_REGISTRY_ENTRIES = 300


def _catalog(source: str, local_root: Path | None) -> ContractCatalog:
    if source == 'sample':
        return ContractCatalog(SAMPLE_ROOT)
    if source == 'local' and local_root is not None:
        return ContractCatalog(local_root)
    raise ValueError('Registry source unavailable; hosted mode exposes sample records only')


def registry_listing(local_root: Path | None) -> dict[str, Any]:
    entries = []
    for source in ('sample', 'local') if local_root is not None else ('sample',):
        catalog = _catalog(source, local_root)
        for family in sorted(CONTRACT_TYPES):
            for identity in catalog.list_identities(family):
                for revision in catalog.list_revisions(family, identity):
                    if len(entries) >= MAX_REGISTRY_ENTRIES:
                        raise ValueError('Registry listing exceeds 300 records; narrow the registry root')
                    entries.append({'source': source, 'kind': family,
                                    'identity': identity, 'revision': revision})
    return {'entries': entries, 'local_enabled': local_root is not None,
            'local_root': str(local_root) if local_root is not None else None,
            'sample_label': 'Illustrative offline catalog; not an active or trusted robot registry'}


def registry_revision(source: str, kind: str, identity: str, revision: str,
                      local_root: Path | None) -> dict[str, Any]:
    if not all(isinstance(item, str) and 0 < len(item) <= 128
               for item in (source, kind, identity, revision)) or kind not in CONTRACT_TYPES:
        raise ValueError('Exact contract family, identity and revision required')
    document = _catalog(source, local_root).revision(kind, identity, revision)
    return {'source': source, 'kind': kind, 'identity': identity,
            'revision': revision, 'document': document,
            'status': 'READ_ONLY_SAMPLE' if source == 'sample' else 'REGISTERED_OFFLINE_ONLY'}


def register_workspace_revision(raw_documents: Any, file_id: str,
                                local_root: Path | None) -> dict[str, Any]:
    if local_root is None:
        raise PermissionError('Registry writes require an explicitly configured local registry root')
    documents = parse_workspace(raw_documents)
    selected = next((doc for doc in documents if doc.file_id == file_id), None)
    if selected is None or selected.kind not in CONTRACT_TYPES or not isinstance(selected.value, dict):
        raise ValueError('Select a supported schema-backed contract JSON document')
    result = validate_document(raw_documents, file_id)
    assessment = result['documents'][0]['report']
    if assessment['decision'] != 'VALID':
        codes = ', '.join(f['code'] for f in assessment['findings'][:5])
        raise ValueError(f'Registration blocked: selected document {assessment["decision"]} ({codes})')
    record = ContractCatalog(local_root).register(selected.kind, selected.value)
    # Registration establishes immutable storage only, not activation or physical trust.
    return {key: value for key, value in record.items() if key != 'path'}
