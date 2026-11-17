"""Small reviewed offline companion requirements for domain document validation.

This configuration cannot disable JSON Schema or local invariant checking.
No setting constitutes physical admission, map registration or evidence trust.
"""
from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import yaml

from ..errors import ConfigurationError
from ..storage.contract_catalog import CONTRACT_TYPES
from ..yaml_loader import NoDuplicateSafeLoader


COMPANIONS = frozenset({'profile', 'capabilities', 'zones', 'resources'})


@dataclass(frozen=True)
class DomainValidationSettings:
    document_type: str
    required_companions: frozenset[str]

    def check_companions(self, *, profile=None, capabilities=None,
                         zones=None, resources=None) -> None:
        inputs = {'profile': profile, 'capabilities': capabilities,
                  'zones': zones, 'resources': resources}
        missing = sorted(key for key in self.required_companions if inputs[key] is None)
        if missing:
            raise ConfigurationError('Required cross-file inputs unavailable: ' + ', '.join(missing))


def load_domain_validation_settings(document_type: str,
                                    path: str | Path | None = None) -> DomainValidationSettings:
    if document_type not in CONTRACT_TYPES:
        raise ConfigurationError('Unsupported validation config contract: ' + str(document_type))
    try:
        if path is None:
            raw = resources.files('validation_config.companions').joinpath(document_type + '.yaml').read_text(encoding='utf-8')
        else:
            raw = Path(path).read_text(encoding='utf-8')
        obj = yaml.load(raw, Loader=NoDuplicateSafeLoader)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ConfigurationError(f'Invalid domain validation configuration: {exc}') from exc
    if not isinstance(obj, dict) or set(obj) != {'version', 'document_type', 'required_companions'}:
        raise ConfigurationError('Domain validation config requires version, document_type, required_companions')
    if type(obj['version']) is not int or obj['version'] != 1 or obj['document_type'] != document_type:
        raise ConfigurationError('Domain validation configuration identity/version mismatch')
    requested = obj['required_companions']
    if (not isinstance(requested, list) or len(requested) != len(set(map(str, requested)))
            or any(not isinstance(item, str) or item not in COMPANIONS for item in requested)):
        raise ConfigurationError('Unsupported/duplicate companion type in validation settings')
    # Do not silently accept irrelevant checks (which would otherwise be no-ops).
    permitted = {
        'robot_profile': {'capabilities'},
        'capabilities': {'profile'},
        'operating_context': {'profile', 'zones'},
        'semantic_zones': {'resources'},
        'environment_resource': {'zones'},
        'spatial_registration': {'zones', 'resources'},
        'verification_rule': {'capabilities'},
        'task': {'profile', 'capabilities', 'zones', 'resources'},
        'command': set(), 'feedback': set(), 'issue_policies': set(),
        'verification_policy': set(),
        'evidence_record': set(), 'composite_execution': set(),
    }
    if set(requested) - permitted[document_type]:
        raise ConfigurationError(f'Companion validation not implemented for {document_type}')
    return DomainValidationSettings(document_type, frozenset(requested))
