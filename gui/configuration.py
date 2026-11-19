"""Reviewed YAML configuration workbench, separate from runtime execution.

Packaged files are exposed as editable copies. Only an explicitly enabled,
localhost-only server may replace an existing allowlisted file on disk.
"""
from __future__ import annotations

from hashlib import sha256
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

import yaml

from backbone_contracts.resolution.config import (
    load_policy, load_policy_selection, load_rules,
)
from backbone_contracts.validation.domain_settings import load_domain_validation_settings
from backbone_contracts.validation.config import (
    load_robot_state_validation_document, robot_state_validation_settings_from_document,
)
from backbone_contracts.validation.robot_state_checks import robot_state_check_bindings_from_document
from backbone_contracts.yaml_loader import NoDuplicateSafeLoader


CONFIG_ROOT = Path(__file__).resolve().parents[1] / 'src' / 'transport_schema'
CONFIG_LOCK = Lock()
MAX_CONFIG_CHARS = 250_000


def _category(relative: Path) -> str | None:
    parts = relative.parts
    if relative.suffix != '.yaml':
        return None
    if (len(parts) == 5 and parts[:2] == ('resolution', 'contracts')
            and parts[3] == 'rules'):
        return 'resolution_rule'
    if len(parts) == 3 and parts[:2] == ('resolution', 'policies') and parts[2] != 'catalog.yaml':
        return 'resolution_policy'
    if len(parts) == 4 and parts[:3] == ('resolution', 'policies', 'selections'):
        return 'resolution_selection'
    if len(parts) == 3 and parts[:2] == ('validation_config', 'checks'):
        return 'mathematical_checks'
    if len(parts) == 3 and parts[:2] == ('validation_config', 'companions'):
        return 'validation_companions'
    return None


def _catalog(root: Path) -> dict[str, tuple[Path, str]]:
    result = {}
    for family in ('resolution', 'validation_config'):
        for file in (root / family).rglob('*.yaml'):
            relative = file.relative_to(root)
            category = _category(relative)
            if category and file.is_file() and not file.is_symlink():
                result[relative.as_posix()] = (file, category)
    return result


def _target(path: str, root: Path) -> tuple[Path, str]:
    if not isinstance(path, str) or not path or len(path) > 250:
        raise ValueError('Select one packaged YAML configuration')
    entry = _catalog(root).get(path)
    if entry is None:
        raise ValueError('YAML configuration is not in the approved catalog')
    file, category = entry
    # The GUI cannot follow a symlink out of (or within) the configuration tree.
    for candidate in (file, *file.parents):
        if candidate == root.parent:
            break
        if candidate.is_symlink():
            raise ValueError('Symlinked configuration paths are not supported')
    if not file.resolve().is_relative_to(root.resolve()):
        raise ValueError('Configuration path is outside the package')
    return file, category


def _digest(text: str) -> str:
    return sha256(text.encode('utf-8')).hexdigest()


def list_configurations(root: Path = CONFIG_ROOT) -> dict:
    files = []
    for path, (file, category) in sorted(_catalog(root).items()):
        files.append({'path': path, 'category': category, 'group': 'checks' if category.startswith(('mathematical_', 'validation_')) else 'resolution',
                      'name': file.name, 'label': str(Path(path).parent.relative_to('resolution' if path.startswith('resolution/') else 'validation_config'))})
    return {'entries': files}


def read_configuration(path: str, root: Path = CONFIG_ROOT) -> dict:
    file, category = _target(path, root)
    text = file.read_text(encoding='utf-8')
    if len(text) > MAX_CONFIG_CHARS:
        raise ValueError('Configuration exceeds the editor limit')
    return {'path': path, 'category': category, 'text': text, 'sha256': _digest(text)}


def validate_configuration(path: str, text: str, root: Path = CONFIG_ROOT) -> dict:
    _, category = _target(path, root)
    if not isinstance(text, str) or len(text) > MAX_CONFIG_CHARS:
        raise ValueError('Configuration text missing or too large')
    data = yaml.load(text, Loader=NoDuplicateSafeLoader)
    if not isinstance(data, dict):
        raise ValueError('YAML root must be a mapping')
    # Use the production loaders and their reviewed registries, not an ad hoc
    # parser that could mistakenly label an unsafe configuration as valid.
    with NamedTemporaryFile(mode='w', encoding='utf-8', suffix='.yaml') as copy:
        copy.write(text)
        copy.flush()
        p = Path(path)
        if category == 'resolution_rule':
            family = p.parts[2]
            load_rules(copy.name, document_type=family)
        elif category == 'resolution_policy':
            policy = load_policy(copy.name)
            if policy.mode.lower() + '.yaml' != p.name:
                raise ValueError('Policy filename/mode mismatch')
        elif category == 'resolution_selection':
            selection = load_policy_selection(copy.name)
            if selection.document_type + '.yaml' != p.name:
                raise ValueError('Policy selection filename/document type mismatch')
        elif category == 'mathematical_checks':
            if p.name != 'robot_state.yaml':
                raise ValueError('No registered mathematical-check validator for this file')
            obj = load_robot_state_validation_document(copy.name)
            robot_state_validation_settings_from_document(obj)
            robot_state_check_bindings_from_document(obj)
        elif category == 'validation_companions':
            family = p.name.removesuffix('.cross_file.yaml').removesuffix('.yaml')
            load_domain_validation_settings(family, copy.name)
        else:
            raise ValueError('Unsupported configuration category')
    return {'valid': True, 'message': 'PASS · YAML structure and registered configuration constraints validated. Not activated or physically approved.'}


def replace_configuration(path: str, text: str, expected_sha256: str, *,
                          root: Path = CONFIG_ROOT, enabled: bool = False) -> dict:
    if not enabled:
        raise PermissionError('Local configuration overwrite is disabled')
    if not isinstance(expected_sha256, str) or len(expected_sha256) != 64:
        raise ValueError('Original SHA-256 is required to prevent lost updates')
    file, _ = _target(path, root)
    validate_configuration(path, text, root)
    with CONFIG_LOCK:
        file, _ = _target(path, root)
        previous = file.read_text(encoding='utf-8')
        if _digest(previous) != expected_sha256:
            raise FileExistsError('Configuration changed on disk; reload before overwriting')
        # Write beside the allowlisted original and atomically replace it.
        temp_path = None
        try:
            with NamedTemporaryFile(mode='w', encoding='utf-8', dir=file.parent,
                                    prefix='.workbench-', suffix='.yaml', delete=False) as output:
                temp_path = Path(output.name)
                os.chmod(temp_path, file.stat().st_mode & 0o777)
                output.write(text)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temp_path, file)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
    return {'path': path, 'sha256': _digest(text), 'message': 'Saved to local package. Restart the relevant Python services before using updated rules.'}
