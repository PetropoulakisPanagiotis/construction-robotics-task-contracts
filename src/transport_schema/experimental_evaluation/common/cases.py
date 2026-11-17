"""Load immutable, declared offline case inputs; never infer ground truth from outputs."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from backbone_contracts.storage.json_codec import strict_json_loads

ROOT = Path(__file__).resolve().parents[1]
FAMILIES = ('E1_structural_local', 'E2_cross_contract', 'E3_resolution', 'E4_verification')


def read_json(path: Path):
    return strict_json_loads(path.read_text(encoding='utf-8'))


def load_cases(family: str):
    if family not in FAMILIES:
        raise ValueError(f'Unknown experiment: {family}')
    root = ROOT / 'offline' / family
    expected = read_json(root / 'expected.json')
    cases = sorted((root / 'cases').glob('*.json'))
    if len(cases) != len(expected):
        raise ValueError(f'{family}: case/expectation count differs')
    records = []
    for path in cases:
        case = read_json(path)
        case_id = case['case_id']
        if case_id != path.stem or case_id not in expected:
            raise ValueError(f'Unmatched case: {path.name}')
        records.append((case, expected[case_id]))
    if len({case['case_id'] for case, _ in records}) != len(records):
        raise ValueError(f'{family}: duplicate case IDs')
    return records


def fixture(family: str, name: str):
    """Restrict a case to frozen fixtures inside its experiment family."""
    if family not in FAMILIES or not isinstance(name, str):
        raise ValueError('Invalid fixture')
    base = (ROOT / 'offline' / family / 'fixtures').resolve()
    path = (base / name).resolve()
    if not path.is_relative_to(base) or path.suffix != '.json':
        raise ValueError('Fixture path escapes experiment dataset')
    return read_json(path)


def patch(value, operations):
    """Apply explicit JSON Pointer mutations to an in-memory copy (fixture untouched)."""
    candidate = deepcopy(value)
    for operation in operations:
        tokens = [t.replace('~1', '/').replace('~0', '~')
                  for t in operation['path'].split('/')[1:]]
        if not operation['path'].startswith('/') or not tokens or any(t == '' for t in tokens):
            raise ValueError('Expected nonempty JSON Pointer')
        parent = candidate
        for token in tokens[:-1]:
            parent = parent[int(token)] if isinstance(parent, list) else parent[token]
        key = int(tokens[-1]) if isinstance(parent, list) else tokens[-1]
        if operation['op'] == 'set':
            parent[key] = deepcopy(operation['value'])
        elif operation['op'] == 'remove':
            if isinstance(parent, list):
                parent.pop(key)
            else:
                del parent[key]
        elif operation['op'] == 'append':
            target = parent[key]
            if not isinstance(target, list):
                raise ValueError('Append requires a list')
            target.append(deepcopy(operation['value']))
        else:
            raise ValueError('Unsupported case mutation')
    return candidate


def dataset_digest(family: str) -> str:
    """Hash frozen fixtures, case definitions, and expected labels deterministically."""
    if family not in FAMILIES:
        raise ValueError('Unknown experiment family')
    root = ROOT / 'offline' / family
    digest = sha256()
    for path in sorted(root.rglob('*.json')):
        digest.update(path.relative_to(root).as_posix().encode('utf-8'))
        digest.update(b'\0')
        digest.update(path.read_bytes())
        digest.update(b'\0')
    return digest.hexdigest()
